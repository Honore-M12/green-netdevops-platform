# Infrastructure R1

## Prérequis

Docker, k3d, kubectl 1.34–1.36, Bash, Make, Python 3.12, curl et flock.
Le cluster utilise k3s v1.35.5-k3s1. Les versions réellement utilisées sont
à relever sur la machine de référence avec `docker version`, `k3d version`
et `kubectl version --client`.

## Organisation

Les manifests sont dans `apps/namespace.yaml`, `apps/web/deployment.yaml`,
`apps/api/deployment.yaml`, `apps/db/postgresql.yaml` et
`apps/batch/cronjob.yaml`. Le manifeste PostgreSQL est livré séparément
par son responsable. Les images locales sont green-api:local et green-batch:local.

## Commandes

Avant intégration, `make up-infra`, `make test-infra` et
`make reset-infra` pilotent l'infrastructure. Le démarrage et les tests
complets attendent le manifeste PostgreSQL. `make down-infra` arrête
le cluster en conservant les données.

Après livraison de R2 et R3, `make up` démarre infrastructure, réseau
puis monitoring. `make down` suit l'ordre inverse. `make reset` utilise
NETWORK_API_URL et restaure les liens avant les nœuds. Définir cette variable
si l'API réseau n'utilise pas le port par défaut 8080, par exemple 8180 sur
la machine de référence. Les opérations utilisent le verrou situé à côté de
DECISION_LOG et refusent une transaction en attente.

`make deploy` met à jour les applications et le monitoring. Le déploiement
de référence est manuel. Ne pas le lancer pendant une expérimentation.
`make test` lance les tests locaux R1 et R4. `make engine` démarre le moteur
sur l'hôte. Les scénarios sont pilotés par R2.

## Essais

`make test-e1` vérifie les accès HTTP et la résolution depuis un pod après
installation de la supervision. En cas d'échec, consigner le résultat et
coordonner le repli avec R2.

`E5_STANDALONE=1 make test-node-cycle` est réservé à un cluster isolé,
avant intégration réseau et sans moteur actif. Le test évacue agent-2,
mesure son arrêt et son retour Ready, puis vérifie l'infrastructure.
Les données temporaires des pods évacués peuvent être perdues.

Consigner les résultats réels dans `docs/tests/`. Les essais de bout en bout
restent à exécuter sur la machine de référence.
