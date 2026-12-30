from datetime import timedelta
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tests.common import TransactionCase, new_test_user


class TestExams(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.s = env['exam.session'].create(dict(name='QA', date_from='2037-01-10', date_to='2037-01-12', minimum=1, maximum=2))
        cls.slots = env['exam.slot'].create([
            dict(session_id=cls.s.id, start=f'2037-01-10 {a}:00', end=f'2037-01-10 {b}:00')
            for a, b in [('08:00', '10:00'), ('09:30', '11:00'), ('10:15', '11:15'), ('12:00', '14:00')]])
        cls.rooms = env['exam.room'].create([
            dict(code='QA' + i, name=i, kind='lab', capacity=20) for i in 'ABC'])
        cls.people = env['exam.staff'].create([
            dict(name=i, code='QA' + i, department='GI', email=i + '@example.invalid', daily_limit=1)
            for i in 'XYZ'])
        cls.groups = env['exam.group'].create([dict(code='QA' + i, name=i, size=20) for i in 'AB'])
        cls.subject = env['exam.subject'].create(dict(name='QA', code='QAT'))
        cls.paper = env['exam.paper'].create(dict(name='Épreuve QA', semester='S5', session_id=cls.s.id,
            subject_id=cls.subject.id, teacher_id=cls.people[0].id, required_kind='lab',
            slot_id=cls.slots[0].id, group_ids=[Command.set(cls.groups[0].ids)]))
        cls.line = env['exam.line'].create(dict(exam_id=cls.paper.id, room_id=cls.rooms[0].id,
            seats=20, staff_ids=[Command.set(cls.people[0].ids)]))

    def other(self, slot):
        return self.paper.copy({'name': 'Autre épreuve', 'slot_id': slot.id, 'group_ids': [Command.set(self.groups[1].ids)]})

    def assign(self, paper, room, person):
        return self.env['exam.line'].create(dict(exam_id=paper.id, room_id=room.id, seats=20, staff_ids=[Command.set(person.ids)]))

    def test_local_times(self):
        slot = self.env['exam.slot'].create(dict(session_id=self.s.id, day='2037-01-11', from_hour=9, to_hour=10.5))
        self.assertIn('09:00 – 10:30', slot.display_name)
        slot.write({'to_hour': 11.25})
        self.assertIn('09:00 – 11:15', slot.display_name)
        with self.assertRaises(ValidationError):
            slot.write({'day': '2037-02-01'})
        with self.assertRaises(ValidationError):
            slot.write({'to_hour': 8})

    def test_group_and_room(self):
        other = self.other(self.slots[1])
        with self.assertRaisesRegex(ValidationError, 'groupe'):
            other.group_ids = self.groups[0]
        with self.assertRaisesRegex(ValidationError, 'occupée'):
            self.assign(other, self.rooms[0], self.people[1])
        with self.assertRaisesRegex(ValidationError, 'déjà en surveillance'):
            self.assign(other, self.rooms[1], self.people[0])

    def test_capacity_and_type(self):
        with self.assertRaises(ValidationError):
            self.rooms[0].capacity = 18
        with self.assertRaises(ValidationError):
            self.rooms[0].kind = 'amphi'
        with self.assertRaises(ValidationError):
            self.line.seats = 21
        with self.assertRaises(ValidationError):
            self.line.staff_ids = self.people

    def test_absence(self):
        for field, obj in [('room_id', self.rooms[0]), ('staff_id', self.people[0])]:
            with self.assertRaises(ValidationError):
                self.env['exam.absence'].create({field: obj.id, 'start': self.slots[1].start, 'end': self.slots[1].end})
        with self.assertRaises(ValidationError):
            self.people[0].enabled = False
        with self.assertRaises(ValidationError):
            self.rooms[0].available = False

    def test_rest_daily_limits(self):
        other = self.other(self.slots[2])
        with self.assertRaisesRegex(ValidationError, 'repos'):
            self.assign(other, self.rooms[1], self.people[0])
        other.slot_id = self.slots[3]
        with self.assertRaisesRegex(ValidationError, 'plafond'):
            self.assign(other, self.rooms[1], self.people[0])
        self.people[0].daily_limit = 2
        self.assign(other, self.rooms[1], self.people[0])
        with self.assertRaisesRegex(ValidationError, 'repos'):
            self.slots[3].start = self.slots[0].end + timedelta(minutes=10)

    def test_auto_split_and_missing(self):
        self.line.unlink()
        self.paper.write({'group_ids': [Command.set(self.groups.ids)], 'slot_id': False})
        self.s.action_schedule()
        self.assertEqual(self.s.state, 'draft')
        self.assertTrue(self.paper.ready)
        self.assertEqual(len(self.paper.line_ids), 2)
        self.assertEqual(len(self.paper.line_ids.staff_ids), 2)
        self.assertFalse(self.s.notice_ids)
        self.paper.line_ids.unlink()
        self.people.enabled = False
        self.s.write({'minimum': 99999, 'maximum': 99999})
        self.s.action_schedule()
        self.assertFalse(self.paper.ready)
        self.assertIn('insuffisants', self.s.summary)

    def test_workflow(self):
        with self.assertRaises(UserError):
            self.s.action_publish()
        self.line.seats = 18
        with self.assertRaises(ValidationError):
            self.s.action_validate()
        self.line.seats = 20
        self.s.action_validate()
        with self.assertRaises(UserError):
            self.line.unlink()
        with self.assertRaises(UserError):
            self.paper.name = 'Modification'
        self.s.action_publish()
        self.assertEqual(len(self.s.notice_ids), 1)
        self.assertFalse(self.s.notice_ids.mail_id)
        self.assertTrue(self.s.notice_ids._pdf().startswith(b'%PDF'))
        self.s.action_reopen()
        self.line.staff_ids = self.people[1]
        self.s.action_validate()
        self.s.action_publish()
        self.assertEqual(len(self.s.notice_ids), 3)
        self.assertEqual(len(self.s.notice_ids.filtered(lambda n: not n.rows)), 1)
        self.s.action_reopen()
        self.s.action_validate()
        self.s.action_publish()
        self.assertEqual(len(self.s.notice_ids), 3)

    def test_rights_and_queue(self):
        planner = new_test_user(self.env, login='qa_planner', groups='exam_management.group_planner')
        reader = new_test_user(self.env, login='qa_reader')
        outsider = new_test_user(self.env, login='qa_unauthorized')
        with self.assertRaises(AccessError):
            self.s.with_user(planner).action_validate()
        self.assertFalse(self.s.with_user(reader).has_access('read'))
        self.people[0].user_id = reader
        self.s.simulation = False
        self.s.action_validate()
        with patch.object(type(self.env['mail.mail']), 'send_after_commit', autospec=True) as dispatch:
            self.s.action_publish()
            notice = self.s.notice_ids
            dispatch.assert_called_once_with(notice.mail_id)
            self.s.action_reopen()
            self.s.action_validate()
            self.s.action_publish()
            dispatch.assert_called_once_with(notice.mail_id)
        self.assertEqual(notice.mail_id.state, 'outgoing')
        self.assertEqual(notice.mail_id.email_to, self.people[0].email)
        self.assertTrue(notice.mail_id.attachment_ids)
        self.assertTrue(notice.internal)
        self.assertTrue(notice.with_user(reader).has_access('read'))
        self.assertFalse(notice.with_user(outsider).has_access('read'))
        with self.assertRaises(AccessError):
            notice.with_user(outsider)._pdf()

    def test_review_does_not_publish(self):
        self.line.staff_ids = False
        action = self.s.action_review()
        self.assertEqual(action['res_id'], self.s.id)
        self.assertEqual(self.s.missing_count, 1)
        self.assertIn('0/1', self.paper.diagnostic)
        with self.assertRaisesRegex(ValidationError, 'Planning incomplet'):
            self.s.action_validate()
        self.assertFalse(self.s.notice_ids)
        self.assertEqual(self.s.state, 'draft')
        self.line.staff_ids = self.people[1]
        self.assertEqual(self.s.check_count, 1)
        self.assertEqual(self.s.duty_count, 1)
        self.assertEqual(self.s.room_count, 1)
        self.assertEqual(self.paper.diagnostic, 'Prête')

    def test_cross_session_and_boundaries(self):
        secondary = self.s.copy({'name': 'Session parallèle'})
        start = self.slots[0].end
        slot = self.env['exam.slot'].create(dict(session_id=secondary.id, start=start, end=start + timedelta(hours=1)))
        other = self.paper.copy({'session_id': secondary.id, 'slot_id': slot.id})
        self.assign(other, self.rooms[0], self.people[1])
        with self.assertRaisesRegex(ValidationError, 'groupe'):
            slot.start = start - timedelta(minutes=1)
        other.group_ids = self.groups[1]
        with self.assertRaisesRegex(ValidationError, 'occupée'):
            slot.start = start - timedelta(minutes=1)
        with self.assertRaisesRegex(ValidationError, 'repos'):
            other.line_ids.staff_ids = self.people[0]

    def test_change_only_affected(self):
        second = self.other(self.slots[3])
        self.assign(second, self.rooms[1], self.people[1])
        self.s.action_validate()
        self.s.action_publish()
        original = self.s.notice_ids
        self.assertEqual(len(original), 2)
        self.s.action_reopen()
        self.paper.instructions = 'Accès par la porte sud.'
        self.s.action_validate()
        self.s.action_publish()
        update = self.s.notice_ids - original
        self.assertEqual(len(update), 1)
        self.assertEqual(update.staff_id, self.people[0])
        self.assertIn('porte sud', update.content)
        self.assertNotIn('Autre épreuve', update.content)
        self.assertFalse(update.mail_id)

    def test_coloured_mail_and_cancellation(self):
        self.s.simulation = False
        person = self.people[0]

        def publish():
            self.s.action_validate()
            self.s.action_publish()
            return self.s.notice_ids.filtered(lambda n: n.staff_id == person).sorted('id')[-1]

        with patch.object(type(self.env['mail.mail']), 'send_after_commit', autospec=True):
            initial = publish()
            self.assertIn('Convocation de surveillance', initial.mail_id.body_html)
            self.assertIn('#eff6ff', initial.mail_id.body_html)
            self.s.action_reopen()
            self.line.room_id = self.rooms[1]
            self.paper.instructions = 'Utiliser la porte <b>nord</b> & vérifier les cartes.'
            change = publish()
            self.assertIn('#fff4e5', change.mail_id.body_html)
            self.assertIn('QAA · A → QAB · B', change.mail_id.body_html)
            self.assertIn('&lt;b&gt;nord&lt;/b&gt;', change.mail_id.body_html)
            self.s.action_reopen()
            self.line.staff_ids = self.people[1]
            cancelled = publish()
            self.assertEqual(cancelled.mail_id.subject, 'Annulation de surveillance · QA')
            self.assertIn('#fff1f2', cancelled.mail_id.body_html)
            self.assertIn('Vous n’avez plus de surveillance', cancelled.content)
            self.assertNotIn('Vos surveillances', cancelled.content)
            self.assertTrue(cancelled.mail_id.attachment_ids)
            self.s.action_reopen()
            self.line.staff_ids = person
            restored = publish()
            self.assertIn('Nouvelle convocation', restored.mail_id.body_html)
            self.assertIn('#eff6ff', restored.mail_id.body_html)
            self.assertIn('#fff1f2', cancelled.content)

    def test_partial_removal_is_an_update(self):
        self.people[0].daily_limit = 2
        second = self.other(self.slots[3])
        line = self.assign(second, self.rooms[1], self.people[0])
        self.s.action_validate()
        self.s.action_publish()
        initial = self.s.notice_ids
        self.s.action_reopen()
        line.staff_ids = self.people[1]
        self.s.action_validate()
        self.s.action_publish()
        change = (self.s.notice_ids - initial).filtered(lambda n: n.staff_id == self.people[0])
        self.assertIn('Retrait · Autre épreuve', change.content)
        self.assertIn('Épreuve QA', change.content)
        self.assertIn('#fff4e5', change.content)
        self.assertNotIn('Annulation de surveillance', change.content)
        self.assertFalse(change.mail_id)

    def test_balance_and_manual_preservation(self):
        other = self.other(self.slots[3])
        previous = self.line.staff_ids
        self.s.action_schedule()
        self.assertEqual(self.line.staff_ids, previous)
        self.assertTrue(other.ready)
        self.assertNotIn(self.people[0], other.line_ids.staff_ids)
        dashboard = self.s.dashboard(self.s.id)
        self.assertEqual(dashboard['duties'], 2)
        self.assertEqual(dashboard['minutes'], 240)
        self.assertEqual(len(dashboard['days']), 1)
        self.s.action_schedule()
        self.assertEqual(len(self.s.paper_ids.line_ids), 2)
