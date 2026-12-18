# R4 — Moteur d'optimisation

## Informations générales

- Responsable : AGBEVO Kodjo Honoré
- Branche : feature/engine
- Dernière mise à jour : 18 décembre 2026
- Statut : développement autonome terminé, intégration réelle en attente.

## Avancement des tâches

| Tâche | Description | Statut |
|---|---|---|
| R4-T01 | Squelette Python et configuration | Terminé |
| R4-T02 | Clients Prometheus, Kubernetes, Docker et API réseau | Validé avec mocks |
| R4-T03 | Règles de consolidation et de restauration | Terminé |
| R4-T04 | Garde-fous et contrôles de sécurité | Terminé |
| R4-T05 | Exécution transactionnelle de la consolidation | Validé avec mocks |
| R4-T06 | Exécution transactionnelle de la restauration | Validé avec mocks |
| R4-T07 | CPU rightsizing | Validé avec mocks |
| R4-T08 | Journal persistant et réconciliation | Validé avec mocks |
| R4-T09 | Dry-run et métriques du moteur | Implémenté et testé |
| R4-T10 | Intégration réelle et tests E2E | En attente des dépendances |
| R4-T11 | Tests, documentation et CI | Livrables R4 prêts, CI à intégrer |

## Travail réalisé

- Architecture modulaire du moteur Python.
- Collecte et validation des métriques Prometheus.
- Reconstruction des fenêtres historiques.
- Calcul de la demande CPU et de la capacité projetée.
- Détection des opportunités de consolidation et de restauration.
- Garde-fous de sécurité et protection des noeuds critiques.
- Séquences transactionnelles d'arrêt et de démarrage des noeuds.
- Gestion des compensations et des échecs partiels.
- CPU rightsizing avec vérification des rollouts Kubernetes.
- Journal JSONL persistant et rétablissement des cooldowns.
- Réconciliation après interruption ou redémarrage.
- Mode dry-run et exposition des métriques Prometheus.
- Audit technique du moteur et corrections associées.
- Raccordement des exécuteurs au runtime principal.
- Documentation technique et guide d'intégration.

## Tests et validations

- 300 tests unitaires et d'intégration réussis.
- Contrôles Ruff réussis.
- Formatage Python conforme.
- Configuration du moteur validée.
- Dry-run activé par défaut.
- Documentation technique disponible dans engine/README.md.

Ces résultats reposent principalement sur des services simulés.
Les essais E2E sur la plateforme réelle restent à effectuer.

## Dépendances et blocages

### R1 — Infrastructure

- Cluster k3d green opérationnel.
- Kubeconfig et workloads contractuels.
- Protection des noeuds server-0 et agent-0.
- Module nodes.py fournissant stop_node et start_node.

### R2 — Monitoring

Disponibilité des métriques réelles suivantes :

- green_node_active
- green_node_cpu_utilization
- green_pod_cpu_usage_cores
- green_pod_cpu_request_cores

### R3 — Réseau

- Topologie réseau contractuelle.
- API réseau opérationnelle.
- Lecture et modification vérifiées des états des liens.

## Clarification du contrat technique

Une condition supplémentaire de restauration fondée sur la
consommation CPU réelle a été implémentée sur feature/engine.

Elle permet de restaurer des noeuds lorsque la charge réelle
dépasse durablement 75 %, même si les CPU requests restent faibles
après le rightsizing.

Cette évolution est justifiée dans engine/CONTRACT-NOTES.md
et reste à intégrer au contrat partagé après validation collective.

## Prochaines étapes

1. Intégrer les livrables minimaux de R1, R2 et R3.
2. Valider le dry-run avec les observations réelles.
3. Tester la consolidation et la restauration sur le laboratoire.
4. Vérifier les compensations et les mécanismes de récupération.
5. Participer aux scénarios expérimentaux A/B/C.
6. Contribuer à la validation des critères d'acceptation.

## Références

- Code : branche feature/engine.
- Documentation : engine/README.md.
- Clarifications techniques : engine/CONTRACT-NOTES.md.

- Dernier commit significatif : `aceb648`
