from io import BytesIO
from xml.sax.saxutils import escape
from markupsafe import Markup
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle, Spacer
from odoo import api, fields, models, Command, tools
from odoo.exceptions import UserError
from .resources import local


def render_pdf(session, rows, person=None, simulation=False):
    for style in ['Regular', 'Bold']:
        font = 'Exam' + style
        if font not in pdfmetrics.getRegisteredFontNames():
            path = tools.file_path('web/static/fonts/google/Open_Sans/Open_Sans-' + style + '.ttf')
            pdfmetrics.registerFont(TTFont(font, path))
    output = BytesIO()
    title = "Mes surveillances" if person else "Planning général"
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), title=title, leftMargin=34, rightMargin=34,
                            topMargin=106, bottomMargin=50, author="ENSA • Génie informatique")
    navy, teal = '#102f43', '#007d75'

    def frame(canvas, document):
        canvas.setFillColor(colors.HexColor(navy))
        canvas.rect(0, 505, 842, 91, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor('#76e3c7'))
        canvas.setFont('ExamBold', 10)
        canvas.drawString(40, 564, "ENSA    /    UNIVERSITÉ ABDELMALEK ESSAÂDI")
        canvas.setFillColor(colors.white)
        canvas.setFont('ExamBold', 22)
        canvas.drawString(40, 528, title)
        canvas.setFont('ExamBold', 10)
        canvas.drawRightString(801, 530, "DÉMONSTRATION" if simulation else "SERVICE DES EXAMENS")
        canvas.setFillColor(colors.HexColor('#526677'))
        canvas.setFont('ExamRegular', 9)
        canvas.drawString(40, 26, "École Nationale des Sciences Appliquées     •     Horaires de Casablanca")
        canvas.drawRightString(801, 26, f"Page {document.page}")

    normal = ParagraphStyle('body', fontName='ExamRegular', fontSize=9, leading=14, textColor=colors.HexColor(navy))
    bold = ParagraphStyle('label', parent=normal, fontName='ExamBold', fontSize=12, leading=18)
    head = ParagraphStyle('head', parent=normal, fontName='ExamBold', textColor=colors.white)
    story = [Paragraph(escape(session + ('   /   ' + person if person else '')), bold), Spacer(1, 14)]
    titles = ['Date', 'Horaire', 'Épreuve', 'Salle', 'Consignes'] if person else [
        'Date', 'Horaire', 'Épreuve', 'Groupes', 'Salle', 'Places', 'Surveillants']
    data = [[Paragraph(t, head) for t in titles]]
    for row in rows:
        data.append([Paragraph(escape(str(v)).replace('\n', '<br/>'), normal) for v in row])
    widths = [85, 94, 190, 140, 250] if person else [78, 83, 150, 87, 115, 48, 198]
    if rows:
        table = Table(data, colWidths=widths, repeatRows=1, splitInRow=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(teal)),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.HexColor('#edf6f6'), colors.white]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 9), ('BOTTOMPADDING', (0, 0), (-1, -1), 9),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ]))
        story.append(table)
    else:
        story.append(Paragraph("Vous n’avez plus de surveillance prévue pour cette session.", normal))
    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return output.getvalue()


class Publication(models.Model):
    _inherit = 'exam.session'

    def _rows(self, person=None):
        self.ensure_one()
        self.check_access('read')
        if self.state == 'draft':
            raise UserError("Validez d’abord le planning.")
        rows = []
        for p in self.paper_ids.sorted(key=lambda p: (p.start, p.id)):
            for line in p.line_ids:
                if person and person not in line.staff_ids:
                    continue
                room = f"{line.room_id.code} · {line.room_id.name}"
                row = [local(p.start).strftime('%d/%m/%Y'), f"{local(p.start):%H:%M} – {local(p.end):%H:%M}", p.name]
                if person:
                    row += [room, p.instructions or '—']
                else:
                    row += [', '.join(p.group_ids.mapped('code')), room, line.seats, ', '.join(line.staff_ids.mapped('name'))]
                rows.append(row)
        return rows

    def _distribute(self):
        latest = {}
        for notice in self.notice_ids.sorted('id'):
            latest[notice.staff_id.id] = notice
        count = 0
        mail_ids = []
        for person in self.paper_ids.line_ids.staff_ids | self.notice_ids.staff_id:
            previous = latest.get(person.id)
            rows = self._rows(person)
            if previous and previous.rows == rows and previous.session_name == self.name and previous.email == person.email and previous.recipient == person.name and previous.user_id == person.user_id:
                continue
            if previous and not rows and not previous.rows:
                continue
            prefix = "Mise à jour" if previous else "Surveillances"
            notice = self.env['exam.notice'].sudo().create({
                'name': f"{prefix} · {self.name}", 'session_id': self.id, 'session_name': self.name,
                'staff_id': person.id, 'recipient': person.name, 'user_id': person.user_id.id,
                'email': person.email, 'rows': rows, 'simulation': self.simulation,
            })
            if not self.simulation:
                notice._queue()
                mail_ids.append(notice.mail_id.id)
            count += 1
        # Attendre la confirmation en base, sans attendre le traitement horaire.
        if mail_ids:
            self.env['mail.mail'].sudo().browse(mail_ids).send_after_commit()
        return count

    def action_pdf(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/exam/session/{self.id}/pdf', 'target': 'download'}

    def action_individual(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': "Planning individuel", 'target': 'new',
                'res_model': 'exam.print', 'views': [(False, 'form')], 'context': {'default_session_id': self.id}}


class PrintWizard(models.TransientModel):
    _name = 'exam.print'
    _description = "Planning individuel"

    session_id = fields.Many2one('exam.session', required=True, string="Session")
    staff_ids = fields.Many2many('exam.staff', compute='_staff')
    staff_id = fields.Many2one('exam.staff', required=True, string="Intervenant")

    @api.depends('session_id')
    def _staff(self):
        for w in self:
            w.staff_ids = w.session_id.paper_ids.line_ids.staff_ids

    def action_pdf(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/exam/session/{self.session_id.id}/pdf/{self.staff_id.id}', 'target': 'download'}


class Event(models.Model):
    _name = 'exam.event'
    _description = "Journal des opérations"
    _order = 'id desc'

    name = fields.Char("Opération")
    details = fields.Text("Version validée")
    session_id = fields.Many2one('exam.session', string="Session", ondelete='cascade')
    actor_id = fields.Many2one('res.users', string="Auteur")


class Notice(models.Model):
    _name = 'exam.notice'
    _description = "Notification individuelle"
    _order = "id desc"

    name = fields.Char("Objet")
    session_id = fields.Many2one('exam.session', string="Session", ondelete='restrict')
    session_name = fields.Char("Libellé de session")
    recipient = fields.Char("Destinataire")
    staff_id = fields.Many2one('exam.staff', string="Intervenant", ondelete='restrict')
    user_id = fields.Many2one('res.users', string="Compte")
    email = fields.Char("Adresse")
    rows = fields.Json("Planning envoyé")
    simulation = fields.Boolean("Simulation")
    mail_id = fields.Many2one('mail.mail', string="Courriel", ondelete='set null', groups='exam_management.group_planner')
    status = fields.Char("Envoi", compute='_status', compute_sudo=True)
    internal = fields.Boolean("Boîte Odoo")
    content = fields.Html("Contenu", compute='_content')

    def _status(self):
        labels = {'sent': 'Envoyé', 'outgoing': 'En attente', 'exception': 'Échec', 'cancel': 'Annulé'}
        for n in self:
            n.status = "Simulation" if n.simulation else labels.get(n.mail_id.state, "Indisponible")

    def _content(self):
        for n in self:
            body = Markup('<p>Bonjour %s,</p><p>Voici votre planning pour <b>%s</b> (heure de Casablanca).</p>') % (n.recipient, n.session_name)
            for day, time, title, room, instructions in n.rows or []:
                body += Markup('<p><strong>%s · %s</strong><br/>%s · %s<br/>Consignes · %s</p>') % (day, time, title, room, instructions)
            if not n.rows:
                body += Markup('<p>Vous n’avez plus de surveillance prévue pour cette session.</p>')
            if n.simulation:
                n.content = body + Markup('<p>Simulation sans envoi. Le bouton « Télécharger le PDF » permet de consulter cette version.</p>')
            else:
                n.content = body + Markup('<p>Retrouvez votre PDF en pièce jointe du courriel et dans Odoo, rubrique Mes surveillances, si vous disposez d’un compte associé.</p>')

    def _pdf(self):
        self.ensure_one()
        self.check_access('read')
        return render_pdf(self.session_name, self.rows or [], self.recipient, self.simulation)

    def action_pdf(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/exam/notice/{self.id}/pdf', 'target': 'download'}

    def _queue(self):
        self.ensure_one()
        attachment = self.env['ir.attachment'].create(dict(name='Surveillances.pdf', raw=self._pdf(),
            mimetype='application/pdf', res_model=self._name, res_id=self.id))
        self.mail_id = self.env['mail.mail'].create(dict(subject=self.name, body_html=self.content,
            email_to=self.email, auto_delete=False, attachment_ids=[Command.link(attachment.id)]))
        if self.user_id.active:
            partner = self.user_id.partner_id
            message = self.env['mail.message'].create(dict(message_type='user_notification',
                subject=self.name, body=self.content, partner_ids=[Command.link(partner.id)]))
            self.env['mail.thread']._notify_thread_by_inbox(message, [
                {'id': partner.id, 'uid': self.user_id.id, 'notif': 'inbox'}])
            self.internal = True
