from collections import Counter
from odoo import api, fields, models, Command
from odoo.exceptions import ValidationError, UserError, AccessError
from .resources import ROOM_TYPES, local, lock_plan, overlaps

STATES = [('draft', 'Préparation'), ('valid', 'Validée'), ('published', 'Diffusée')]


class Session(models.Model):
    _name = 'exam.session'
    _description = "Session d’examens"
    _order = 'date_from desc, id desc'

    name = fields.Char("Session", required=True)
    date_from = fields.Date("Du", required=True)
    date_to = fields.Date("Au", required=True)
    minimum = fields.Integer("Minimum par salle", required=True, default=2)
    maximum = fields.Integer("Maximum par salle", required=True, default=3)
    rest = fields.Integer("Repos (minutes)", default=30, required=True)
    state = fields.Selection(STATES, string="État", default='draft', required=True, readonly=True, copy=False)
    simulation = fields.Boolean("Démonstration sans envoi", default=True, copy=False)
    slot_ids = fields.One2many('exam.slot', 'session_id', string="Créneaux")
    paper_ids = fields.One2many('exam.paper', 'session_id', string="Épreuves")
    notice_ids = fields.One2many('exam.notice', 'session_id', string="Diffusions")
    history_ids = fields.One2many('exam.event', 'session_id', string="Historique")
    summary = fields.Text("Bilan de planification", readonly=True, copy=False)
    _dates = models.Constraint("CHECK(date_to >= date_from)", "La période est inversée.")
    _rules = models.Constraint("CHECK(minimum > 0 AND maximum >= minimum AND rest >= 0)", "Bornes de surveillance ou temps de repos invalides.")

    check_count = fields.Integer("Épreuves prêtes", compute='_overview')
    total_count = fields.Integer("Épreuves prévues", compute='_overview')
    room_count = fields.Integer("Réservations", compute='_overview')
    duty_count = fields.Integer("Surveillances", compute='_overview')
    missing_count = fields.Integer("À compléter", compute='_overview')
    coverage = fields.Float("Couverture", compute='_overview')

    @api.depends('paper_ids.ready', 'paper_ids.line_ids.staff_ids')
    def _overview(self):
        for session in self:
            papers = session.paper_ids
            session.total_count = len(papers)
            session.check_count = len(papers.filtered('ready'))
            session.missing_count = session.total_count - session.check_count
            session.room_count = len(papers.line_ids)
            session.duty_count = sum(len(line.staff_ids) for line in papers.line_ids)
            session.coverage = 100 * session.check_count / len(papers) if papers else 0

    def action_review(self):
        self.ensure_one()
        self.check_access('read')
        self.slot_ids._check_dates()
        self.paper_ids._check_plan()
        return {'type': 'ir.actions.act_window', 'target': 'new', 'res_model': self._name,
                'name': 'Contrôle du planning', 'res_id': self.id,
                'views': [(self.env.ref('exam_management.review_form').id, 'form')]}

    def _manager(self):
        self.check_access('write')
        if not self.env.user.has_group('exam_management.group_manager') and not self.env.su:
            raise AccessError("Cette opération est réservée aux responsables des examens.")
        lock_plan(self.env)

    def _draft(self):
        if any(s.state != 'draft' for s in self):
            raise UserError("Rouvrez la session avant de modifier le planning.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.update(state='draft', summary=False)
        return super().create(vals_list)

    def write(self, vals):
        lock_plan(self.env)
        self._draft()
        if {'state', 'summary'} & vals.keys():
            raise AccessError("Utilisez les actions de la session.")
        if 'simulation' in vals and self.notice_ids:
            raise UserError("Le mode de diffusion est fixé après le premier envoi.")
        res = super().write(vals)
        self.slot_ids._check_dates()
        self.paper_ids._check_plan()
        return res

    @api.ondelete(at_uninstall=False)
    def _keep_published(self):
        self._draft()
        if self.history_ids:
            raise UserError("Une session avec historique doit être conservée.")

    def _event(self, label, details=False):
        self.env['exam.event'].sudo().create(dict(session_id=self.id, name=label, actor_id=self.env.uid, details=details))

    def action_validate(self):
        self.ensure_one()
        self._manager()
        self._draft()
        if not self.paper_ids:
            raise ValidationError("Ajoutez au moins une épreuve.")
        self.slot_ids._check_dates()
        pending = self.paper_ids.filtered(lambda p: not p.ready)
        if pending:
            raise ValidationError("Planning incomplet.\n" + "\n".join(
                f"• {p.name} — {p.diagnostic}" for p in pending))
        self.paper_ids._check_plan(complete=True)
        super().write({'state': 'valid', 'summary': "Toutes les épreuves sont complètes et contrôlées."})
        snapshot = [" · ".join(map(str, row)) for row in self._rows()]
        self._event("Validation du planning", "\n".join(snapshot))

    def action_reopen(self):
        self.ensure_one()
        self._manager()
        if self.state == 'draft':
            raise UserError("La session est déjà en préparation.")
        super().write({'state': 'draft', 'summary': False})
        self._event("Réouverture pour correction")

    def action_schedule(self):
        self.ensure_one()
        self.check_access('write')
        self._draft()
        lock_plan(self.env)
        if not self.slot_ids or not self.paper_ids:
            raise UserError("Ajoutez des créneaux et des épreuves à cette session.")
        rooms = self.env['exam.room'].search([('available', '=', True)])
        staff = self.env['exam.staff'].search([('enabled', '=', True)])
        # Conserve les choix manuels. Les épreuves fixes et spécialisées passent en premier.
        todo = self.paper_ids.sorted(key=lambda p: (not p.slot_id, not p.required_kind, -p.size, p.id))
        done, notes = 0, []
        lines = self.env['exam.line'].search([])
        load = Counter()
        hours = Counter()
        for line in self.paper_ids.line_ids:
            for pid in line.staff_ids.ids:
                load[pid] += 1
                hours[pid] += line.exam_id.duration
        for paper in todo:
            if paper.ready:
                continue
            if paper.line_ids:
                notes.append(f"{paper.name} · {paper.diagnostic}.")
                continue
            reasons = set()
            for slot in paper.slot_id or self.slot_ids:
                if paper._group_conflict(slot):
                    reasons.add("groupe occupé")
                    continue
                available = rooms.filtered(lambda r: (not paper.required_kind or r.kind == paper.required_kind)
                                             and r._free(slot, lines))
                chosen, remaining = [], paper.size
                while remaining > 0 and available:
                    # Plus petite salle suffisante, sinon plus grande capacité restante.
                    room = min(available, key=lambda r: (r.capacity < remaining, abs(remaining - r.capacity), r.id))
                    taken = min(remaining, room.capacity)
                    chosen.append((room, taken))
                    remaining -= taken
                    available -= room
                if remaining:
                    reasons.add(f"capacité insuffisante dans les salles compatibles ({paper.size-remaining}/{paper.size} places)")
                    continue
                people = staff.filtered(lambda s: not s._reason(slot, lines)).sorted(key=lambda s: (load[s.id], hours[s.id], s.id))
                if len(people) < self.minimum * len(chosen):
                    reasons.add(f"surveillants insuffisants ({len(people)}/{self.minimum * len(chosen)}) après contrôle des absences, plafonds et repos")
                    continue
                if not paper.slot_id:
                    paper.slot_id = slot
                for room, taken in chosen:
                    team = people[:self.minimum]
                    lines |= self.env['exam.line'].create(dict(exam_id=paper.id, room_id=room.id, seats=taken,
                        staff_ids=[Command.set(team.ids)]))
                    for pid in team.ids:
                        load[pid] += 1
                        hours[pid] += paper.duration
                    people = people[self.minimum:]
                done += 1
                break
            else:
                notes.append(f"{paper.name} · " + ", ".join(sorted(reasons)) + ".")
        message = f"Propositions ajoutées · {done}. Les affectations existantes sont conservées."
        super().write({'summary': '\n'.join([message] + notes)})
        self._event(message + f" {len(notes)} à revoir.", self.summary)

    def action_publish(self):
        self.ensure_one()
        self._manager()
        if self.state != 'valid':
            raise UserError("Validez le planning avant sa diffusion.")
        self.paper_ids._check_plan(complete=True)
        count = self._distribute()
        super().write({'state': 'published'})
        prefix = "Simulation" if self.simulation else "Diffusion"
        self._event(f"{prefix} · {count} notification(s)")
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': prefix, 'type': 'success', 'sticky': False,
                           'message': f"{count} notification(s) individuelle(s) créée(s)." if count else "Aucun changement à signaler.",
                           'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    def action_calendar(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'exam.paper',
                'views': [(False, 'calendar'), (False, 'list'), (False, 'form')],
                'domain': [('session_id', '=', self.id)],
                'context': {'initial_date': str(self.date_from) + ' 12:00:00', 'default_session_id': self.id}}


class Slot(models.Model):
    _name = 'exam.slot'
    _inherit = 'exam.period'
    _description = "Créneau d’examen"
    _order = "start, id"

    session_id = fields.Many2one('exam.session', required=True, string="Session", ondelete='cascade')
    free_rooms = fields.Many2many('exam.room', compute='_availability', string="Salles libres")
    free_staff = fields.Many2many('exam.staff', compute='_availability', string="Intervenants disponibles")
    _unique = models.Constraint('UNIQUE(session_id, start, "end")', "Ce créneau existe déjà.")

    @api.depends('start', 'end')
    def _compute_display_name(self):
        for s in self:
            s.display_name = (f"{local(s.start):%d/%m/%Y · %H:%M} – {local(s.end):%H:%M}" if s.start and s.end else "Créneau")

    def _availability(self):
        lines = self.env['exam.line'].search([])
        for slot in self:
            slot.free_rooms = self.env['exam.room'].search([]).filtered(lambda r: r._free(slot, lines)) if slot.start and slot.end else False
            slot.free_staff = self.env['exam.staff'].search([]).filtered(lambda p: not p._reason(slot, lines)) if slot.start and slot.end else False

    @api.constrains('start', 'end', 'session_id')
    def _check_dates(self):
        for slot in self:
            day = local(slot.start).date()
            if slot.end <= slot.start or day != local(slot.end).date():
                raise ValidationError("Le créneau doit commencer et finir le même jour, dans l’ordre chronologique.")
            if not slot.session_id.date_from <= day <= slot.session_id.date_to:
                raise ValidationError("Le créneau est hors session (heure de Casablanca).")

    @api.model_create_multi
    def create(self, vals_list):
        lock_plan(self.env)
        slots = super().create(vals_list)
        slots.session_id._draft()
        return slots

    def write(self, vals):
        lock_plan(self.env)
        self.session_id._draft()
        result = super().write(vals)
        self.session_id._draft()
        self.env['exam.paper'].search([('slot_id', 'in', self.ids)])._check_plan()
        return result

    @api.ondelete(at_uninstall=False)
    def _can_delete(self):
        self.session_id._draft()


class Paper(models.Model):
    _name = 'exam.paper'
    _description = "Épreuve"
    _order = "start, id"

    name = fields.Char("Intitulé", required=True)
    session_id = fields.Many2one('exam.session', string="Session", required=True, ondelete='restrict', index=True)
    state = fields.Selection(related='session_id.state', string="État")
    subject_id = fields.Many2one('exam.subject', string="Matière", required=True, ondelete='restrict')
    code = fields.Char(related='subject_id.code', string="Code matière")
    program = fields.Char("Filière", required=True, default="Génie informatique")
    level = fields.Char("Niveau", required=True, default="GI3")
    semester = fields.Char("Semestre", required=True)
    kind = fields.Selection([('normal', 'Normal'), ('resit', 'Rattrapage'), ('test', 'Contrôle')],
                            default='normal', required=True, string="Type")
    teacher_id = fields.Many2one('exam.staff', string="Responsable", required=True, ondelete='restrict')
    group_ids = fields.Many2many('exam.group', string="Groupes", required=True)
    size = fields.Integer("Effectif", compute='_totals', store=True)
    required_kind = fields.Selection(ROOM_TYPES, string="Type de salle requis")
    slot_id = fields.Many2one('exam.slot', string="Créneau", ondelete='restrict', index=True)
    start = fields.Datetime(related='slot_id.start', string="Début", store=True)
    end = fields.Datetime(related='slot_id.end', string="Fin", store=True)
    campus_start = fields.Char("Début local", compute='_campus_time')
    campus_end = fields.Char("Fin locale", compute='_campus_time')
    duration = fields.Float("Durée", compute='_totals', store=True)
    line_ids = fields.One2many('exam.line', 'exam_id', string="Affectations")
    assigned = fields.Integer("Places affectées", compute='_totals', store=True)
    ready = fields.Boolean("Prête", compute='_totals', store=True)
    rooms = fields.Char("Salles", compute='_labels')
    people = fields.Char("Surveillants", compute='_labels')
    instructions = fields.Text("Consignes")

    diagnostic = fields.Char("Contrôle", compute='_diagnose')

    @api.depends('slot_id', 'size', 'assigned', 'line_ids.staff_ids', 'line_ids.room_id.code', 'session_id.minimum')
    def _diagnose(self):
        for p in self:
            missing = []
            if not p.slot_id:
                missing.append("créneau manquant")
            if not p.size:
                missing.append("groupes manquants")
            if p.assigned != p.size:
                missing.append(f"{p.assigned}/{p.size} places attribuées")
            for line in p.line_ids:
                if len(line.staff_ids) < p.session_id.minimum:
                    missing.append(f"{line.room_id.code} · {len(line.staff_ids)}/{p.session_id.minimum} surveillants")
            p.diagnostic = " • ".join(missing) or "Prête"

    @api.depends('start', 'end')
    def _campus_time(self):
        for paper in self:
            paper.campus_start = local(paper.start).strftime('%Y-%m-%d %H:%M:%S') if paper.start else False
            paper.campus_end = local(paper.end).strftime('%Y-%m-%d %H:%M:%S') if paper.end else False

    @api.depends('line_ids.room_id.code', 'line_ids.staff_ids.name')
    def _labels(self):
        for p in self:
            p.rooms = ', '.join(p.line_ids.room_id.mapped('code'))
            p.people = ', '.join(p.line_ids.staff_ids.mapped('name'))

    @api.depends('group_ids.size', 'slot_id.start', 'slot_id.end', 'line_ids.seats',
                 'line_ids.staff_ids', 'session_id.minimum')
    def _totals(self):
        for p in self:
            p.size = sum(p.group_ids.mapped('size'))
            p.assigned = sum(p.line_ids.mapped('seats'))
            p.duration = (p.end - p.start).total_seconds() / 3600 if p.start and p.end else 0
            p.ready = bool(p.slot_id and p.size and p.assigned == p.size and
                           all(len(l.staff_ids) >= p.session_id.minimum for l in p.line_ids))

    @api.onchange('session_id')
    def _reset_slot(self):
        if self.slot_id.session_id != self.session_id:
            self.slot_id = False

    def _editable(self):
        self.session_id._draft()

    @api.model_create_multi
    def create(self, vals_list):
        lock_plan(self.env)
        papers = super().create(vals_list)
        papers._editable()
        papers._check_plan()
        return papers

    def write(self, vals):
        lock_plan(self.env)
        self._editable()
        result = super().write(vals)
        self._editable()
        self._check_plan()
        return result

    @api.ondelete(at_uninstall=False)
    def _can_delete(self):
        lock_plan(self.env)
        self._editable()

    def _group_conflict(self, slot):
        return self.search([('id', '!=', self.id), ('group_ids', 'in', self.group_ids.ids),
                            ('start', '<', slot.end), ('end', '>', slot.start)], limit=1)

    def _check_plan(self, complete=False):
        if not self:
            return
        lines = self.env['exam.line'].search([])
        for p in self:
            slot = p.slot_id
            def fail(msg):
                raise ValidationError(f"{p.name} — {msg}")
            if not p.group_ids:
                fail("sélectionnez au moins un groupe.")
            if slot and slot.session_id != p.session_id:
                fail("créneau d’une autre session.")
            if not slot and p.line_ids:
                fail("sélectionnez un créneau avant d’affecter une salle.")
            if slot:
                conflict = p._group_conflict(slot)
                if conflict:
                    fail(f"groupe déjà convoqué pour « {conflict.name} ».")
            for line in p.line_ids:
                room = line.room_id
                others = lines - line
                if line.seats > room.capacity or line.seats < 1:
                    fail(f"{room.code} doit accueillir entre 1 et {room.capacity} étudiants.")
                if p.required_kind and room.kind != p.required_kind:
                    fail(f"type incompatible pour {room.code}.")
                reason = room._unavailable_reason(slot, others)
                if reason:
                    fail(reason)
                if len(line.staff_ids) > p.session_id.maximum:
                    fail(f"maximum de {p.session_id.maximum} surveillants par salle.")
                for person in line.staff_ids:
                    reason = person._reason(slot, others)
                    if reason:
                        fail(f"{person.name} · {reason}.")
            if p.assigned > p.size:
                fail(f"{p.assigned} places attribuées pour seulement {p.size} étudiants.")
            if complete and not p.ready:
                fail(f"vérifiez le créneau, les places ({p.assigned}/{p.size}) et le minimum de {p.session_id.minimum} surveillant(s) par salle.")


class Line(models.Model):
    _name = 'exam.line'
    _description = "Affectation en salle"
    _rec_name = 'room_id'

    exam_id = fields.Many2one('exam.paper', required=True, string="Épreuve", ondelete='cascade', index=True)
    room_id = fields.Many2one('exam.room', required=True, string="Salle", ondelete='restrict')
    capacity = fields.Integer(related='room_id.capacity', string="Capacité")
    slot_id = fields.Many2one(related='exam_id.slot_id', string="Créneau")
    start = fields.Datetime(related='exam_id.start', string="Début")
    end = fields.Datetime(related='exam_id.end', string="Fin")
    seats = fields.Integer("Étudiants", required=True)
    staff_ids = fields.Many2many('exam.staff', 'exam_line_staff_rel', 'line_id', 'staff_id', string="Surveillants")
    _unique = models.Constraint('UNIQUE(exam_id, room_id)', "Une seule ligne par salle et par épreuve.")

    @api.model_create_multi
    def create(self, vals_list):
        lock_plan(self.env)
        records = super().create(vals_list)
        records.exam_id._editable()
        records.exam_id._check_plan()
        return records

    def write(self, vals):
        lock_plan(self.env)
        self.exam_id._editable()
        result = super().write(vals)
        self.exam_id._editable()
        self.exam_id._check_plan()
        return result

    @api.ondelete(at_uninstall=False)
    def _can_delete(self):
        lock_plan(self.env)
        self.exam_id._editable()
