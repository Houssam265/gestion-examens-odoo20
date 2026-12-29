import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

import { calendarView } from "@web/views/calendar/calendar_view";
import { CalendarModel } from "@web/views/calendar/calendar_model";

// Le serveur est la référence horaire, y compris si la base de fuseaux du navigateur est ancienne.
class CampusCalendar extends CalendarModel {
    normalizeRecord(raw) {
        const record = super.normalizeRecord(raw);
        if (raw.campus_start && raw.campus_end) {
            record.start = luxon.DateTime.fromSQL(raw.campus_start);
            record.end = luxon.DateTime.fromSQL(raw.campus_end);
            record.duration = record.end.diff(record.start, "hours").hours;
        }
        return record;
    }
}
registry.category("views").add("exam_calendar", { ...calendarView, Model: CampusCalendar });

class ExamDashboard extends Component {
    static template = "exam_management.Dashboard";
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ data: {}, filter: "all", query: "", day: "" });
        onWillStart(() => this.load(this.props.state?.session));
    }

    async load(id = false) {
        this.state.data = await this.orm.call("exam.session", "dashboard", [Number(id) || false]);
        this.state.day = "";
        this.state.filter = "all";
        this.state.query = "";
        this.props.updateActionState?.({ session: this.state.data.id });
    }

    get rows() {
        const normalize = (s) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
        const terms = normalize(this.state.query.trim()).split(/\s+/);
        return this.state.data.papers.filter(p =>
            (this.state.filter === "all" || !p.ready) &&
            (!this.state.day || this.state.day === p.day) &&
            terms.every(term => normalize([p.name, p.subject, p.code, p.groups, p.rooms, p.day,
                p.staff, p.level, p.semester, p.program, p.teacher].join(" ")).includes(term))
        );
    }

    hours(minutes) {
        return Math.floor(minutes / 60) + " h" + (minutes % 60 ? " " + String(minutes % 60).padStart(2, "0") : "");
    }

    get metrics() {
        const d = this.state.data;
        return [
            { name: "Épreuves", icon: "description", value: d.total, model: "paper", tone: "jade" },
            { name: "Étudiants", icon: "school", value: d.students, model: "group", ids: d.groups, tone: "blue" },
            { name: "Salles mobilisées", icon: "business", value: d.rooms, model: "room", ids: d.room_ids, tone: "gold" },
            { name: "Surveillants", icon: "groups", value: d.staff, model: "staff", ids: d.staff_ids, tone: "plum" },
        ];
    }

    open(model, id = false) {
        return this.action.doAction({
            type: "ir.actions.act_window", res_model: "exam." + model,
            views: [[false, "form"]], res_id: id,
            context: model === "paper" ? { default_session_id: this.state.data.id } : {},
        });
    }

    list(item) {
        const domain = item.ids ? [["id", "in", item.ids]] : [["session_id", "=", this.state.data.id]];
        return this.action.doAction({
            type: "ir.actions.act_window", res_model: "exam." + item.model, name: item.name,
            views: [[false, "list"], [false, "form"]], domain,
            context: item.model === "paper" ? { default_session_id: this.state.data.id } : {},
        });
    }

    calendar() {
        const d = this.state.data;
        return this.action.doAction({
            type: "ir.actions.act_window", name: d.name, res_model: "exam.paper",
            views: [[false, "calendar"], [false, "list"], [false, "form"]],
            context: { initial_date: d.date, default_session_id: d.id },
            domain: [["session_id", "=", d.id]],
        });
    }
}

registry.category("actions").add("exam_management.dashboard", ExamDashboard);
