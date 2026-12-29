from datetime import datetime, timedelta, timezone
from odoo import api, models, Command
from .resources import TZ


class Sample(models.Model):
    _inherit = 'exam.session'

    @api.model
    def _load_sample(self):
        """Jeu fictif optionnel. Aucun compte ni courriel réel n’est utilisé."""
        name = "Session normale · Janvier 2027"
        existing = self.search([('name', '=', name)], limit=1)
        if existing:
            return existing
        session = self.create(dict(name=name, date_from='2027-01-11', date_to='2027-01-15', simulation=True))
        rooms = self.env['exam.room'].create([
            dict(code=code, name=title, capacity=capacity, kind=kind)
            for code, title, capacity, kind in [
                ('A101', 'Salle Atlas', 36, 'standard'), ('A102', 'Salle Rif', 36, 'standard'),
                ('B201', 'Salle Détroit', 44, 'standard'), ('AMP1', 'Amphi Al Khawarizmi', 96, 'amphi'),
                ('L01', 'Labo Réseaux', 30, 'lab'), ('L02', 'Labo Systèmes', 32, 'lab')]])
        staff = self.env['exam.staff'].create([
            dict(name=person, code=f'ENS-{i+1:02}', email=f'ens{i+1}@example.invalid',
                 department='Informatique' if i < 6 else 'Mathématiques', kind='external' if i == 7 else 'teacher')
            for i, person in enumerate(['Salma Bennani', 'Yassine Amrani', 'Imane Idrissi', 'Mehdi Alaoui',
                                        'Nora Saidi', 'Omar Mansouri', 'Hiba Amrani', 'Adam Berrada'])])
        groups = self.env['exam.group'].create([
            dict(code=f'GI{year}-{letter}', name=f'GI{year} · Groupe {letter}', size=size)
            for year, letter, size in [(3, 'A', 28), (3, 'B', 30), (2, 'A', 32), (1, 'A', 34)]])
        def utc(day, hour):
            return TZ.localize(datetime(2027, 1, day, hour)).astimezone(timezone.utc).replace(tzinfo=None)
        slots = self.env['exam.slot'].create([
            dict(session_id=session.id, start=utc(day, hour), end=utc(day, hour) + timedelta(hours=2))
            for day in range(11, 16) for hour in (9, 14)])
        self.env['exam.absence'].create([
            dict(room_id=rooms[1].id, start=slots[0].start, end=slots[0].end, reason='Maintenance'),
            dict(staff_id=staff[0].id, start=slots[2].start, end=slots[2].end, reason='Réunion pédagogique')])
        for i, (title, code, group, slot, room) in enumerate([
                ('Programmation Java', 'INF301', groups[:2], 0, 'lab'),
                ('Analyse numérique', 'MAT201', groups[2], 0, 'standard'),
                ('Algorithmique', 'INF101', groups[3], 1, 'standard'),
                ('Bases de données', 'INF302', groups[:2], 2, 'amphi'),
                ('Systèmes d’exploitation', 'INF202', groups[2], 3, 'standard'),
                ('Réseaux informatiques', 'INF303', groups[:2], 4, 'standard'),
                ('Architecture des ordinateurs', 'INF102', groups[3], 4, 'standard'),
                ('Génie logiciel', 'INF304', groups[:2], 6, 'amphi'),
                ('Structures de données', 'INF203', groups[2], 7, 'standard'),
                ('ERP et développement Odoo', 'INF305', groups[:2], 8, 'lab')]):
            subject = self.env['exam.subject'].create({'code': code, 'name': title})
            level = group[0].code[:3]
            self.env['exam.paper'].create(dict(name=title, subject_id=subject.id, session_id=session.id,
                semester={'GI3': 'S5', 'GI2': 'S3', 'GI1': 'S1'}[level], level=level,
                group_ids=[Command.set(group.ids)], teacher_id=staff[i % len(staff)].id,
                slot_id=slots[slot].id, required_kind=room,
                instructions="Présence 15 minutes avant le début. Vérifier les cartes d’étudiant."))
        session.action_schedule()
        return session
