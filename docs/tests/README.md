# Preuves des essais R1

Les tests locaux Python sont exécutables avec
`python3 -m unittest discover -s infra/tests -v`.

## E1 — Accès

Après démarrage de R2, lancer `make test-e1`. Relever la date,
les réponses des quatre services, la résolution et la réponse HTTP depuis
un pod. Ajouter le résultat du repli si nécessaire.

## E5 — Cycle de nœud

Avant intégration R3, dans un environnement isolé sans moteur actif,
lancer `E5_STANDALONE=1 make test-node-cycle`. Reporter les durées du drain,
de l'arrêt, du passage NotReady, du démarrage et du retour Ready.
Communiquer la durée de drain à R4 pour le délai majoré de 50 %.

## E3 — Collecte RAPL

Demander à chaque membre les résultats de l'essai RAPL réalisé sous Linux
natif. Noter la machine, la disponibilité de la mesure et les deux lectures
horodatées lorsqu'elles existent. R2 valide les mesures. Les résultats
restent à collecter.
