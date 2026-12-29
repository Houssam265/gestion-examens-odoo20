from collections import Counter
from odoo import api, models
from .resources import local

DAYS = ['Lun.', 'Mar.', 'Mer.', 'Jeu.', 'Ven.', 'Sam.', 'Dim.']
MONTHS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']


def day_label(day):
    return f"{DAYS[day.weekday()]} {day.day} {MONTHS[day.month-1]}"


class Dashboard(models.Model):
    _inherit = "exam.session"

    @api.model
    def dashboard(self, session_id=False):
        self.check_access('read')
        sessions = self.search([])
        if not sessions:
            return {'id': False}
        session = sessions.filtered(lambda s: s.id == session_id)[:1] or sessions[:1]
        papers = session.paper_ids
        people = papers.line_ids.staff_ids
        counts = Counter(pid for line in papers.line_ids for pid in line.staff_ids.ids)
        minutes = Counter()
        for line in papers.line_ids:
            for pid in line.staff_ids.ids:
                minutes[pid] += round(line.exam_id.duration * 60)
        max_count = max(counts.values(), default=1)
        ordered = people.sorted(key=lambda p: (-counts[p.id], p.name))
        return {
            'id': session.id, 'sessions': [{'id': s.id, 'name': s.name} for s in sessions],
            'state': dict(self._fields['state'].selection)[session.state], 'validated': session.state != 'draft',
            'simulation': session.simulation, 'name': session.name,
            'period': f"{day_label(session.date_from)} – {day_label(session.date_to)} {session.date_to.year}",
            'ready': len(papers.filtered('ready')), 'total': len(papers),
            'rooms': len(papers.line_ids.room_id), 'staff': len(people), 'students': sum(papers.group_ids.mapped('size')),
            'groups': papers.group_ids.ids, 'room_ids': papers.line_ids.room_id.ids, 'staff_ids': people.ids,
            'duties': sum(counts.values()), 'minutes': sum(minutes.values()),
            'reservations': len(papers.line_ids),
            'days': list(dict.fromkeys(day_label(local(s.start).date()) for s in session.slot_ids)),
            'date': str(session.date_from) + ' 12:00:00',
            'papers': [dict(id=p.id, name=p.name, code=p.code, level=p.level, size=p.size, groups=', '.join(p.group_ids.mapped('code')),
                            ready=p.ready, rooms=p.rooms, check=p.diagnostic, staff=p.people,
                            subject=p.subject_id.name, semester=p.semester, program=p.program, teacher=p.teacher_id.name, day=day_label(local(p.start).date()) if p.start else 'Sans date',
                            time=f"{local(p.start):%H:%M} – {local(p.end):%H:%M}" if p.start else 'À planifier')
                       for p in papers.sorted(key=lambda p: (not p.start, p.start, p.id))],
            'load': [{'id': p.id, 'name': p.name, 'initials': ''.join(part[0] for part in p.name.split()[:2]),
                      'minutes': minutes[p.id], 'count': counts[p.id], 'percent': round(counts[p.id] * 100 / max_count)} for p in ordered],
        }
