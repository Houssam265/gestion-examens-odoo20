# Gestion des examens • Odoo 20 Community

Module `exam_management` pour la préparation, la validation et la diffusion de plannings d’examens. Interface en français. Les établissements et les dates de l’exemple reprennent le contexte du projet GI3. Les personnes et les affectations sont fictives.

## Installation sur une autre instance

1. Utiliser Odoo 20 Community avec les modules `base`, `web` et `mail`. Les bibliothèques Python `pytz` et `reportlab` doivent être disponibles dans l’environnement Odoo.
2. Copier le dossier `exam_management` dans un répertoire déclaré dans `addons_path`. Redémarrer Odoo, actualiser la liste des applications en mode développeur et installer **Gestion des examens**. La commande équivalente est `odoo-bin -c odoo.conf -d NOM_BASE -i exam_management --stop-after-init` avec le service arrêté.
3. Se connecter avec le compte administrateur principal. Accéder à **Examens → Vue d’ensemble** ou à `/odoo/examens`.
4. Pour une installation de démonstration sur une base vierge, exécuter dans le shell Odoo de la base concernée les deux lignes suivantes.

```python
env['exam.session']._load_sample()
env.cr.commit()
```

Cette étape facultative ajoute la session de janvier 2027 en préparation avec dix épreuves et aucune diffusion. Les codes des salles et des intervenants doivent être libres. L’installation standard ne crée pas de données fictives.

## Droits

| Profil | Actions |
| --- | --- |
| Utilisateur interne | Consulte ses propres notifications et télécharge chaque version individuelle dans **Mes surveillances** si son compte est lié à une fiche. |
| Planificateur | Gère salles, matières, groupes, créneaux, intervenants et épreuves. Peut proposer et contrôler des affectations. Consulte les diffusions. |
| Responsable des examens | Peut aussi valider, diffuser, rouvrir et corriger une session. Ce rôle est donné à l’administrateur principal à l’installation. |

Configurer les droits dans la fiche utilisateur Odoo. Les permissions de lecture du journal sont définies dans `security/ir.access.csv`. Les actions de validation et de diffusion vérifient le rôle côté serveur. Les routes de téléchargement contrôlent les droits de lecture avant de générer les documents.

## Créer une session

1. Dans **Ressources**, saisir les salles et les intervenants avec leurs plafonds, puis les matières et les groupes. Chaque groupe représente un ensemble distinct d’étudiants. La disponibilité est supposée permanente hors des périodes d’indisponibilité.
2. Dans **Planification → Sessions**, définir les dates, les limites de surveillants par salle et le repos en minutes. Ajouter les créneaux puis enregistrer la session. La saisie se fait à l’heure de Casablanca, sur une seule journée par créneau.
3. Contrôler les ressources libres dans **Planification → Disponibilités**. Créer les épreuves avec leurs groupes et leur éventuel type de salle obligatoire. Laisser le créneau vide pour une recherche automatique ou imposer un créneau existant.
4. En mode manuel, renseigner une ligne par salle avec le nombre réel d’étudiants et les surveillants. En mode assisté, ouvrir la session et cliquer sur **Proposer un planning**. Le bilan signale les épreuves à revoir. Les lignes déjà saisies restent en place. Pour recalculer une épreuve, retirer ses affectations et éventuellement son créneau en préparation.
5. **Contrôler** ouvre le bilan de chaque épreuve. Il indique le créneau manquant, les places à attribuer ou les surveillants à ajouter. Le dernier calcul reste visible dans la fiche. Après une modification manuelle, consulter le contrôle pour connaître la couverture actuelle.
6. **Valider** vérifie les contraintes, verrouille les données et rend disponibles les PDF général et individuel. **Simuler la diffusion** crée uniquement les entrées de démonstration du journal. Pour une vraie session, le responsable doit désactiver le mode démonstration avant validation et confirmer **Diffuser**. Le mode reste fixe après les premières notifications.
7. Pour une correction, choisir **Rouvrir**, modifier le planning, valider puis diffuser à nouveau. Chaque validation conserve une version du planning dans **Historique**. Chaque diffusion compare les données individuelles à la dernière version, y compris les retraits de surveillance.

## Notifications

Après confirmation de **Diffuser**, Odoo tente l’envoi dès que la diffusion est enregistrée en base, sans attendre la tâche planifiée de messagerie. Seuls les courriels de cette diffusion sont traités. Chaque destinataire reçoit son propre PDF. Une correction déclenche uniquement les envois nécessaires.

Le titre et la couleur de l’encadré indiquent ce qui change pour chaque intervenant.

| Encadré | Quand apparaît-il ? |
| --- | --- |
| Bleu · Convocation | Première affectation ou nouvelle convocation après une annulation. |
| Orange · Modification du planning | Il reste au moins une surveillance. Le courriel détaille les changements de salle, de date ou d’horaire et les missions ajoutées ou retirées. |
| Rouge · Annulation de surveillance | La dernière surveillance de la session a été retirée. Le courriel et le PDF confirment cette annulation. |

Pour consulter un courriel déjà produit, ouvrir sa ligne dans **Journal de diffusion**. Le contenu conservé reste celui de la diffusion d’origine.

Le journal indique **Envoyé** quand le serveur sortant accepte le courriel. La réception et la lecture dépendent ensuite de la messagerie du destinataire. En cas d’échec, vérifier l’adresse et la configuration du serveur sortant. Un compte Odoo interne actif renseigné sur la fiche reçoit aussi une notification dans sa boîte Odoo. Les adresses en `example.invalid` servent uniquement à la démonstration.

## Conception et limites

- `exam.session` regroupe des `exam.slot` et des `exam.paper`. Chaque épreuve référence une matière, un responsable, des groupes et des lignes `exam.line` associant salle, effectif et surveillants.
- La détection de chevauchement compare les intervalles demi-ouverts. Deux créneaux contigus peuvent partager une salle. Le délai de repos des surveillants tient compte des deux sessions. Les groupes et les ressources sont contrôlés entre sessions.
- L’algorithme glouton commence par les créneaux imposés puis les besoins spécialisés et les grands effectifs. Pour chaque créneau, il cherche la plus petite salle suffisante ou cumule plusieurs salles. Il attribue le minimum requis en privilégiant les intervenants qui ont le moins de missions dans la session. À nombre égal, la durée cumulée sert à départager les intervenants. Il ne garantit pas un optimum global. Une intervention manuelle peut débloquer une proposition incomplète.
- La recherche du tableau de bord combine les mots saisis, sans tenir compte des accents ni de la casse. Par exemple, sélectionner le lundi puis saisir `GI3 S5 Java`. Le panneau de répartition affiche les heures et le nombre de missions par personne.
- Le tableau de bord OWL, le calendrier, la saisie locale et les PDF partagent l’heure de référence de Casablanca. Le tableau de bord compte les groupes distincts pour éviter de recompter leurs étudiants à chaque examen.
- Les listes et formulaires sont des vues Odoo. Les PDF sont produits en mémoire avec ReportLab et les polices d’Odoo. Les documents officiels sont accessibles uniquement après validation.

## Tests

Dans une base de test dédiée, lancer `odoo-bin -c odoo.conf -d BASE_TEST -i exam_management --test-tags /exam_management --stop-after-init`. Remplacer `-i` par `-u` si le module est déjà installé. Les 14 tests couvrent les conflits entre sessions, les créneaux consécutifs, la conservation des affectations manuelles et les notifications ciblées. Ils vérifient aussi les chevauchements, les capacités, les indisponibilités, les repos, les plafonds, la répartition automatique, les horaires, les droits, les PDF, le contenu des courriels et la distinction entre retrait partiel et annulation complète.
