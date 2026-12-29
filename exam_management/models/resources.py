from datetime import datetime, timedelta, timezone
import pytz
from odoo import api, fields, models, tools
from odoo.exceptions import ValidationError, UserError

ROOM_TYPES = [('standard', 'Salle classique'), ('amphi', 'Amphithéâtre'), ('lab', 'Laboratoire informatique')]
TZ = pytz.timezone("Africa/Casablanca")


def local(dt):
    return dt.replace(tzinfo=timezone.utc).astimezone(TZ)


def overlaps(a, b):
    return a.start < b.end and b.start < a.end


def lock_plan(env):
    # Force concurrent scheduling transactions to retry on a fresh snapshot.
    env.cr.execute("UPDATE exam_session SET write_date=write_date WHERE id=(SELECT min(id) FROM exam_session)")


class Resource(models.AbstractModel):
    _name = 'exam.resource'
    _description = "Ressource du planning"
    _order = "name"

    name = fields.Char("Nom", required=True)
    code = fields.Char("Code", required=True)
    _code_unique = models.Constraint("UNIQUE(code)", "Ce code existe déjà.")

    @api.constrains('code', 'name')
    def _nonempty(self):
        for rec in self:
            if not rec.name.strip() or not rec.code.strip():
                raise ValidationError("Le nom et le code sont obligatoires.")

    def write(self, vals):
        lock_plan(self.env)
        exams = self._related_exams()
        if self._protected() & vals.keys():
            exams._editable()
        result = super().write(vals)
        exams._check_plan()
        return result

    def _protected(self):
        return {'code', 'name'}


class Room(models.Model):
    _name = "exam.room"
    _inherit = "exam.resource"
    _description = "Salle d’examen"

    capacity = fields.Integer("Places d’examen", required=True, default=30)
    kind = fields.Selection(ROOM_TYPES, string="Type", required=True, default='standard')
    available = fields.Boolean("Disponible", default=True)
    absence_ids = fields.One2many("exam.absence", "room_id", string="Indisponibilités")
    line_ids = fields.One2many("exam.line", "room_id", string="Examens")
    _capacity = models.Constraint("CHECK(capacity > 0)", "La capacité doit être positive.")

    def _related_exams(self):
        return self.line_ids.exam_id

    def _unavailable_reason(self, slot, lines):
        if not self.available:
            return f"{self.code} est désactivée."
        if any(overlaps(slot, a) for a in self.absence_ids):
            return f"{self.code} est indisponible sur ce créneau."
        for line in lines:
            if line.room_id == self and overlaps(slot, line.exam_id.slot_id):
                return f"{self.code} est déjà occupée par « {line.exam_id.name} »."
        return False

    def _free(self, slot, lines):
        return not self._unavailable_reason(slot, lines)


class Staff(models.Model):
    _name = "exam.staff"
    _inherit = "exam.resource"
    _description = "Intervenant"

    code = fields.Char("Matricule", required=True)
    email = fields.Char("Courriel professionnel", required=True)
    department = fields.Char("Département", required=True)
    kind = fields.Selection([('teacher', 'Enseignant permanent'), ('external', 'Vacataire'),
                             ('admin', 'Personnel administratif')], string="Statut", default='teacher', required=True)
    user_id = fields.Many2one("res.users", string="Compte Odoo", domain=[('share', '=', False)], ondelete='restrict')
    enabled = fields.Boolean("Actif", default=True)
    daily_limit = fields.Integer("Maximum par jour", default=2, required=True)
    absence_ids = fields.One2many("exam.absence", "staff_id", string="Indisponibilités")
    line_ids = fields.Many2many("exam.line", "exam_line_staff_rel", "staff_id", "line_id", string="Surveillances", readonly=True)
    _daily = models.Constraint("CHECK(daily_limit > 0)", "Le plafond journalier doit être positif.")
    _user = models.Constraint("UNIQUE(user_id)", "Ce compte est déjà associé à un intervenant.")

    @api.constrains('email', 'user_id')
    def _check_email(self):
        for rec in self:
            if not tools.email_normalize(rec.email) or len(tools.email_split(rec.email)) != 1:
                raise ValidationError("Saisissez une seule adresse professionnelle valide.")
            if rec.user_id.share:
                raise ValidationError("Choisissez un compte interne.")

    def _related_exams(self):
        return self.line_ids.exam_id

    def _protected(self):
        return super()._protected() | {'line_ids', 'user_id', 'email'}

    @api.model_create_multi
    def create(self, vals_list):
        if any('line_ids' in vals for vals in vals_list):
            raise UserError("Affectez les surveillants depuis l’épreuve.")
        return super().create(vals_list)

    def write(self, vals):
        if 'line_ids' in vals:
            raise UserError("Affectez les surveillants depuis l’épreuve.")
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _keep_assignments(self):
        if self.line_ids:
            raise UserError("Retirez d’abord les affectations de cet intervenant.")

    def _reason(self, slot, lines):
        if not self.enabled or any(overlaps(slot, a) for a in self.absence_ids):
            return "indisponible"
        count = 0
        for line in lines:
            if self not in line.staff_ids:
                continue
            other = line.exam_id.slot_id
            if overlaps(slot, other):
                return f"déjà en surveillance pour « {line.exam_id.name} » ({line.room_id.code})"
            gap = max(slot.start - other.end, other.start - slot.end)
            if gap.total_seconds() < 60 * max(slot.session_id.rest, other.session_id.rest):
                return f"temps de repos insuffisant avant ou après « {line.exam_id.name} »"
            if local(slot.start).date() == local(other.start).date():
                count += 1
        if count >= self.daily_limit:
            return f"plafond journalier atteint ({self.daily_limit})"
        return False


class Subject(models.Model):
    _name = 'exam.subject'
    _inherit = 'exam.resource'
    _description = "Matière"

    def _related_exams(self):
        return self.env['exam.paper'].search([('subject_id', 'in', self.ids)])


class Group(models.Model):
    _name = 'exam.group'
    _inherit = 'exam.resource'
    _description = "Groupe d’étudiants"

    size = fields.Integer("Effectif", required=True)
    _positive = models.Constraint('CHECK(size > 0)', "L’effectif doit être positif.")

    def _protected(self):
        return super()._protected() | {'size'}

    def _related_exams(self):
        return self.env['exam.paper'].search([('group_ids', 'in', self.ids)])

    @api.ondelete(at_uninstall=False)
    def _keep_groups(self):
        if self._related_exams():
            raise UserError("Ce groupe est rattaché à une épreuve.")


class CampusPeriod(models.AbstractModel):
    _name = 'exam.period'
    _description = "Horaires de Casablanca"

    start = fields.Datetime("Début", required=True)
    end = fields.Datetime("Fin", required=True)
    day = fields.Date("Date", compute='_wall_time', readonly=False)
    last_day = fields.Date("Date de fin", compute='_wall_time', readonly=False)
    from_hour = fields.Float("Heure de début", compute='_wall_time', readonly=False)
    to_hour = fields.Float("Heure de fin", compute='_wall_time', readonly=False)

    @api.depends('start', 'end')
    def _wall_time(self):
        for rec in self:
            start = local(rec.start) if rec.start else None
            end = local(rec.end) if rec.end else None
            rec.day = start.date() if start else False
            rec.last_day = end.date() if end else False
            rec.from_hour = start.hour + start.minute / 60 if start else 0
            rec.to_hour = end.hour + end.minute / 60 if end else 0

    def _utc_values(self, values):
        # Saisie civile de l’école, indépendante du fuseau configuré sur le navigateur.
        vals = dict(values)
        if {'day', 'last_day', 'from_hour', 'to_hour'}.isdisjoint(vals):
            return vals

        def utc(day, hour):
            if not day or not 0 <= round(hour * 60) < 1440:
                raise ValidationError("Précisez une date et une heure entre 00 h 00 et 23 h 59.")
            dt = datetime.combine(fields.Date.to_date(day), datetime.min.time()) + timedelta(minutes=round(hour * 60))
            try:
                return TZ.localize(dt, is_dst=None).astimezone(timezone.utc).replace(tzinfo=None)
            except pytz.InvalidTimeError as exc:
                raise ValidationError("Horaire ambigu ou inexistant lors du changement d’heure.") from exc

        day = vals.pop('day', self.day if self else False)
        last = vals.pop('last_day', self.last_day if self else day)
        vals['start'] = utc(day, vals.pop('from_hour', self.from_hour if self else 0))
        vals['end'] = utc(day if self._name == 'exam.slot' else last,
                          vals.pop('to_hour', self.to_hour if self else 0))
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._utc_values(v) for v in vals_list])

    def write(self, vals):
        for record in self:
            super(CampusPeriod, record).write(record._utc_values(vals))
        return True


class Absence(models.Model):
    _inherit = 'exam.period'
    _name = 'exam.absence'
    _description = "Indisponibilité"
    _order = 'start'
    _rec_name = 'start'

    room_id = fields.Many2one('exam.room', string="Salle", ondelete="cascade")
    staff_id = fields.Many2one('exam.staff', string="Intervenant", ondelete="cascade")
    reason = fields.Char("Motif")
    _period = models.Constraint('CHECK("end" > start)', "La fin doit suivre le début.")
    _target = models.Constraint('CHECK(num_nonnulls(room_id, staff_id) = 1)', "Choisissez une salle ou un intervenant.")

    @api.constrains('room_id', 'staff_id', 'start', 'end')
    def _check_period(self):
        lock_plan(self.env)
        (self.room_id.line_ids | self.staff_id.line_ids).exam_id._check_plan()
