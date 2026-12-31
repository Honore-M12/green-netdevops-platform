# Suivi d'avancement - R3 Réseau et programmabilité

- Responsable : Amine Laghaout
- Branche : feature/network
- Dernière mise à jour : 30/12/2026
- Tâche actuelle : R3-T01
- Statut : En cours

## Travail réalisé

- Préparation de l'environnement Ubuntu sur AWS EC2.
- Provisionnement de l'infrastructure avec Terraform.
- Installation de Docker et Containerlab.
- Déploiement de deux routeurs FRRouting.
- Création de trois clients Alpine simulant les nœuds.
- Configuration des interfaces et des sous-réseaux.
- Configuration persistante des routeurs FRR.
- Validation manuelle du contrôle de LINK-A1.

## Tests et validations

| Test | Résultat |
|------|----------|
| Déploiement des 5 conteneurs | Réussi |
| Connectivité r1-r2 | 0 % de perte |
| Connectivité LINK-S0 | 0 % de perte |
| Connectivité LINK-A0 | 0 % de perte |
| Connectivité LINK-A1 | 0 % de perte |
| Désactivation LINK-A1 | Réussie |
| Vérification état DOWN | Réussie |
| Maintien des liens protégés | Réussi |
| Réactivation LINK-A1 | Réussie |
| Vérification état UP | Réussie |
| Redéploiement avec configurations FRR | Réussi |
| Connectivité après redéploiement | 0 % de perte |

## Périmètre des tests

Les tests ont été réalisés sur un laboratoire Docker
avec deux routeurs FRRouting et trois conteneurs Alpine.

Le cycle manuel DOWN/UP a été validé avant le
redéploiement avec les configurations persistantes.

L'intégration réelle avec Kubernetes reste à effectuer.

## Travail restant

- Automatisation des actions réseau avec Ansible.
- Développement de l'API REST.
- Intégration avec k3d.
- Ajout du troisième routeur et de LINK-A2.
- Finalisation du maillage.
- Exposition des métriques Prometheus.
- Génération de trafic iperf3.
- Tests d'intégration et vidéo de démonstration.

## Dépendances et blocages

- R1 : disponibilité du cluster k3d pour l'essai E4.
- R2 : intégration des métriques réseau.
- R4 : intégration de l'API avec le moteur.

Aucun blocage pour le développement individuel.

## Prochaine étape

R3-T03 - Automatisation des actions disable,
enable et verify avec Ansible.
