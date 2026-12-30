# Gestion des examens · Odoo 20 Community

Le module **[exam_management](exam_management/)** aide le service des examens à préparer une session, à répartir les étudiants entre les salles et à organiser les surveillances. Le responsable contrôle les affectations avant de valider et diffuser le planning.

## Installation

1. Copier le dossier `exam_management` dans un répertoire déclaré dans `addons_path`, ou ajouter la racine de ce dépôt à ce paramètre.
2. Redémarrer Odoo 20 Community et actualiser la liste des applications en mode développeur.
3. Installer **Gestion des examens**, puis ouvrir **Examens → Vue d’ensemble**.

Le [guide du module](exam_management/README.md) précise les dépendances, les droits, le chargement du jeu de démonstration et la commande de test.

## Parcours de démonstration

La session fictive de janvier 2027 comprend dix épreuves pour quatre groupes. Pour Programmation Java, 58 étudiants doivent disposer d’un poste informatique. Le module propose 32 places dans le laboratoire L02 et 26 dans le laboratoire L01.

- Vérifier les capacités, les absences, les conflits de créneaux et le temps de repos.
- Ajuster la proposition manuellement, puis consulter le calendrier et le tableau de bord.
- Valider la session et générer les plannings PDF général et individuel.
- Simuler la diffusion, modifier une affectation et vérifier que seuls les intervenants concernés reçoivent une mise à jour.

## Code source

| Dossier | Contenu |
| --- | --- |
| [Modèles](exam_management/models/) | Ressources, affectations, contrôles et diffusion |
| [Interface](exam_management/static/src/) | Tableau de bord OWL et styles |
| [Vues](exam_management/views/) | Formulaires, listes, calendrier et menus |
| [Sécurité](exam_management/security/) | Groupes et droits d’accès |
| [Tests](exam_management/tests/test_exam.py) | 14 tests automatisés sous Odoo |
