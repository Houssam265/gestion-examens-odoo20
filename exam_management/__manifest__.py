{
    "name": "Gestion des examens",
    "summary": "Sessions, salles, surveillances et plannings universitaires",
    "version": "20.0.1.1.0",
    "category": "Education",
    "license": "LGPL-3",
    "author": "GI3 • ENSA",
    "depends": ["base", "web", "mail"],
    "external_dependencies": {"python": ["reportlab", "pytz"]},
    "data": [
        "security/groups.xml",
        "security/ir.access.csv",
        "views/resources.xml",
        "views/planning.xml",
        "views/menu.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "exam_management/static/src/dashboard.js",
            "exam_management/static/src/dashboard.xml",
            "exam_management/static/src/exams.scss",
        ],
    },
    "application": True,
    "installable": True,
}
