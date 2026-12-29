from odoo import http
from odoo.http import request
from odoo.http.stream import content_disposition
from werkzeug.exceptions import NotFound
from .models.publication import render_pdf


def download(data, filename):
    return request.make_response(data, headers=[
        ('Content-Type', 'application/pdf'), ('Cache-Control', 'private, no-store'),
        ('Content-Disposition', content_disposition(filename))])


class ExamPDF(http.Controller):
    @http.route(['/exam/session/<int:sid>/pdf', '/exam/session/<int:sid>/pdf/<int:pid>'], auth='user', type='http', methods=['GET'])
    def session_pdf(self, sid, pid=None):
        session = request.env['exam.session'].browse(sid).exists()
        if not session or not session.has_access('read'):
            raise NotFound()
        person = request.env['exam.staff'].browse(pid) if pid else None
        if pid and person not in session.paper_ids.line_ids.staff_ids:
            raise NotFound()
        rows = session._rows(person)
        return download(render_pdf(session.name, rows, person.name if person else None, session.simulation),
                        'Surveillances.pdf' if person else 'Planning-general.pdf')

    @http.route('/exam/notice/<int:nid>/pdf', auth='user', type='http', methods=['GET'])
    def notice_pdf(self, nid):
        notice = request.env['exam.notice'].browse(nid).exists()
        if not notice or not notice.has_access('read'):
            raise NotFound()
        return download(notice._pdf(), 'Surveillances.pdf')

