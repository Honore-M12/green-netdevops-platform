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

---

## Jalon 2 - R3-T03 Automatisation Ansible

Date : 31/12/2026

Branche : feature/network

Commit précédent : 0035b8f

### Travail réalisé

- Installation et configuration d'Ansible.
- Communication locale entre Ansible et Docker.
- Création du fichier de correspondance des liens.
- Développement du Playbook verify.yml.
- Développement du Playbook disable.yml.
- Développement du Playbook enable.yml.
- Mutualisation des tâches dans manage_link.yml.
- Implémentation des contrôles de protection.
- Implémentation de l'idempotence.
- Vérification automatique de l'état des interfaces.

### Tests validés

| Test | Résultat |
|------|----------|
| Communication Ansible-Docker | Réussi |
| Validation syntaxique | Réussie |
| Lecture de l'état DOWN | Réussie |
| Lecture de l'état UP | Réussie |
| Première désactivation | changed=1 |
| Deuxième désactivation | changed=0 |
| Première activation | changed=1 |
| Deuxième activation | changed=0 |
| Connectivité restaurée | 0 % de perte |

### Validation restante

- Refus de désactivation des liens protégés.
- Gestion des identifiants inconnus ou absents.
- Validation sur le troisième routeur.

### Prochaine étape

R3-T04 - Développement de l'API REST avec FastAPI.

---

## Jalon 3 - R3-T04 API REST FastAPI

Date : 01/01/2027

Branche : feature/network

Commit précédent : a0d994d

### Objectif

Développer une API REST permettant au moteur R4
de consulter et de contrôler les liens réseau.

### Travaux réalisés

- Création de l'environnement virtuel Python.
- Installation de FastAPI et Uvicorn.
- Intégration des playbooks Ansible.
- Développement des six endpoints REST.
- Gestion des erreurs HTTP.
- Protection des liens critiques.
- Vérification des états réels des interfaces.
- Implémentation du RESET parallèle.
- Développement des tests automatisés Pytest.
- Documentation technique.

### Résultats expérimentaux

| Test | Résultat |
|------|----------|
| GET /health | HTTP 200 |
| GET /links | 1,983 s |
| Désactivation LINK-A1 | DOWN |
| Réactivation LINK-A1 | UP |
| Protection LINK-S0 | HTTP 403 |
| Protection LINK-A0 | HTTP 403 |
| Identifiant inconnu | HTTP 404 |
| Premier RESET | 2,696 s |
| Deuxième RESET | 2,626 s |
| Temps moyen RESET | 2,661 s |
| Connectivité restaurée | 0 % de perte |
| Tests Pytest | 12/12 réussis |
| Durée des tests | 0,25 s |

### Validation

Les opérations réseau ont été vérifiées sur les interfaces
réelles des routeurs FRR conteneurisés.

Les tests automatisés utilisent des réponses Ansible simulées.

Les deux mesures RESET respectent l'objectif de 5 secondes.

### Limites actuelles

- Deux routeurs FRR déployés.
- Trois liens actifs.
- LINK-A2 réservé à la prochaine extension.
- Nœuds Kubernetes simulés avec Alpine.
- Intégration avec R4 à valider.
- Code HTTP 403 à confirmer avec R4.

### Prochaines étapes

- Validation E4 et E6.
- Extension de la topologie à trois routeurs.
- R3-T05 Exporter Prometheus.
- R3-T06 Générateur de trafic iPerf3.
- R3-T07 Tests et démonstration.

---

## Jalon 4 - Validation technique E4 et E6

Branche : feature/network

Commit précédent : 03052cb

### Travaux réalisés

- Installation de k3d et kubectl.
- Création du cluster Kubernetes e4-test.
- Déploiement d'un serveur et d'un agent Kubernetes.
- Création d'une topologie Containerlab indépendante.
- Intégration avec le type ext-container.
- Configuration de l'interface e4lab0.
- Validation de la connectivité bidirectionnelle.
- Désactivation et restauration du lien côté FRR.
- Vérification de la stabilité du cluster Kubernetes.

### Résultats E4

- Intégration ext-container réussie.
- 20 paquets ICMP reçus sur 20.
- Aucune perte de paquets.
- Deux nœuds Kubernetes Ready.

### Résultats E6

- Désactivation de eth1 confirmée par FRRouting.
- Interruption effective du lien de laboratoire.
- Maintien des deux nœuds Ready après 60 secondes.
- Trois pods système opérationnels.
- Aucun redémarrage des pods.
- Réseau Kubernetes principal opérationnel.
- Restauration de la connectivité sans perte.

### Conclusion

Les essais E4 et E6 sont validés sur le cluster
de test indépendant.

L'intégration sur la plateforme commune reste
à réaliser avec les autres membres.

### Prochaines étapes

- Extension de la topologie à trois routeurs.
- Création du maillage inter-routeurs.
- Intégration du quatrième lien LINK-A2.
- Exporter Prometheus.
- Génération de trafic iPerf3.

---

## Jalon 5 - Architecture Full Mesh et contrôle de quatre liens

Date : 01/01/2027

Branche : feature/network

Commit précédent : bc1296e

### Objectif

Étendre la topologie réseau à trois routeurs FRRouting
interconnectés en maillage complet et intégrer le
quatrième lien au système de contrôle réseau.

### Travaux réalisés

- Ajout du troisième routeur FRRouting.
- Ajout du conteneur agent-2.
- Création du maillage complet entre les trois routeurs.
- Configuration de sept liens réseau.
- Intégration de LINK-A2.
- Adaptation du module Python de communication avec Ansible.
- Adaptation du traitement parallèle de FastAPI.
- Développement du script de validation test-mesh.sh.
- Validation de la désactivation et de la restauration
  des liens contrôlables.

### Résultats expérimentaux

| Test | Résultat |
|------|----------|
| Routeurs FRRouting | 3 |
| Conteneurs Alpine | 4 |
| Liens opérationnels | 7/7 |
| Paquets ICMP reçus | 21/21 |
| Perte de paquets | 0 % |
| Liens supervisés par API | 4/4 |
| Tests automatisés | 12/12 |
| Temps de RESET mesuré | 3,632 secondes |
| Désactivation LINK-A1 | Validée |
| Désactivation LINK-A2 | Validée |
| Maintien des liens protégés | Validé |

### Limites actuelles

Les quatre terminaux Alpine simulent les nœuds Kubernetes.
La connectivité directement adjacente a été validée.
Le routage de bout en bout reste à vérifier.

### Prochaines étapes

- R3-T05 - Exporter Prometheus.
- R3-T06 - Génération de trafic iPerf3.
- R3-T07 - Tests d'intégration et démonstration.

---

## Jalon 6 - R3-T05 Exporter Prometheus

Date : 01/01/2027

Branche : feature/network

Commit précédent : e0845e0

### Objectif

Développer un exporter Prometheus permettant
la supervision des interfaces réseau du laboratoire
et la transmission des métriques nécessaires
au moteur d'optimisation énergétique.

### Travaux réalisés

- Développement d'un exporter Python.
- Intégration de Prometheus Client.
- Collecte des compteurs RX et TX.
- Lecture de l'état opérationnel des interfaces.
- Calcul du débit réseau en octets par seconde.
- Réutilisation du mapping Ansible.
- Gestion des erreurs de collecte.
- Exposition des métriques sur le port 9108.
- Développement des tests unitaires.
- Automatisation des tests d'intégration.

### Métriques exposées

- network_interface_status
- network_interface_bytes_per_second

### Résultats expérimentaux

| Test | Résultat |
|------|----------|
| Interfaces supervisées | 4/4 |
| Détection du trafic ICMP | Validée |
| Débit observé sur LINK-A2 | 689,08 octets/s |
| Détection de la désactivation | Validée |
| Détection de la réactivation | Validée |
| Perte sur les liens maintenus | 0 % |
| Restauration du réseau | Validée |
| Test d'intégration automatisé | Réussi |

### Validation dynamique

Une désactivation de LINK-A2 a été exécutée via
FastAPI et Ansible.

L'exporter a détecté la transition de 1 à 0.

Les trois autres interfaces sont restées opérationnelles.

Après réactivation de LINK-A2, la métrique
est revenue à 1 et la connectivité a été restaurée.

### Intégration collective

L'exporter est disponible localement sur le port 9108.

La connexion avec Prometheus de R2 et l'exploitation
des métriques par le moteur R4 restent à valider
sur la plateforme commune.

### Prochaines étapes

- R3-T06 - Génération de trafic iPerf3.
- R3-T07 - Tests d'intégration et démonstration.

---

## Jalon 7 - R3-T06 Générateur de trafic iPerf3

Date : 01/01/2027

Branche : feature/network

Commit précédent : 35fb6a3

### Objectif

Développer un générateur de trafic réseau programmable
permettant de reproduire différents niveaux de charge
et de valider les métriques réseau de la plateforme.

### Travaux réalisés

- Construction d'une image Docker iPerf3.
- Utilisation des espaces réseau des conteneurs existants.
- Développement du script traffic.sh.
- Développement du script load.sh.
- Génération de trafic UDP contrôlé.
- Pilotage du débit par pourcentage.
- Gestion du démarrage et de l'arrêt des flux.
- Support des quatre liens réseau.
- Validation de plusieurs niveaux de charge.
- Génération simultanée sur deux interfaces.
- Automatisation des expériences avec Python.
- Sauvegarde des résultats au format CSV.

### Premier test expérimental

| Indicateur | Résultat |
|------------|----------|
| Débit demandé | 10 Mbit/s |
| Débit reçu | 10 Mbit/s |
| Durée | 30 secondes |
| Volume transféré | 35,8 MBytes |
| Datagrammes | 3970 |
| Perte | 0 % |
| Gigue | 0,017 ms |

### Validation des scénarios

| Scénario | Cible | Mesure |
|----------|-------|--------|
| LOW | 10 Mbit/s | 10,049 Mbit/s |
| MEDIUM | 50 Mbit/s | 50,229 Mbit/s |
| HIGH | 80 Mbit/s | 80,349 Mbit/s |
| SIMULTANEOUS A1 | 20 Mbit/s | 20,078 Mbit/s |
| SIMULTANEOUS A2 | 40 Mbit/s | 40,176 Mbit/s |

### Validation du pilotage dynamique

| Charge | Débit mesuré |
|--------|--------------|
| 25 % | 25,116 Mbit/s |
| 75 % | 75,342 Mbit/s |
| 0 % | Générateur arrêté |

### Bilan

- 8 contrôles automatisés réussis sur 8.
- Écart maximal observé de 0,49 % sur les débits actifs.
- Détection des paramètres invalides.
- Nettoyage des conteneurs temporaires.
- Maintien des quatre interfaces opérationnelles.

### Intégration collective

Le script load.sh fournit une interface de pilotage
destinée aux scénarios de charge de R2.

La capacité de référence de 100 Mbit/s est configurable.

Le raccordement aux scénarios collectifs et la
corrélation avec la charge réelle restent à valider.

### Prochaines étapes

- R3-T07 - Tests globaux et démonstration.
- Validation collective des interfaces.
- Préparation de la vidéo de secours.

---

## Jalon 8 - R3-T07 Tests globaux et démonstration

Date : 01/01/2027

Branche : feature/network

Commit précédent : c23af56

### Objectif

Valider les fonctionnalités de la composante réseau,
mesurer ses performances et automatiser une
démonstration reproductible.

### Travaux réalisés

- Développement du diagnostic global.
- Automatisation des tests de conformité REST.
- Vérification de l'idempotence.
- Vérification de la protection des liens critiques.
- Vérification des états réels des interfaces.
- Mesure des temps de réponse.
- Calcul statistique des latences.
- Développement du script de reprise de la plateforme.
- Développement du scénario automatisé de démonstration.
- Sauvegarde des résultats expérimentaux au format CSV.

### Résultats des validations

| Catégorie | Résultat |
|-----------|----------|
| Diagnostic global | 32/32 |
| Tests unitaires FastAPI | 12/12 |
| Tests unitaires exporter | 12/12 |
| Tests de trafic | 8/8 |
| Requêtes de conformité REST | 24/24 |
| Connectivité Mesh | 7/7 |

### Performances de l'API

| Indicateur | Valeur |
|------------|--------|
| Minimum | 0,0011 s |
| Moyenne | 1,1186 s |
| Médiane | 1,0255 s |
| P95 | 3,4289 s |
| Maximum | 3,6992 s |
| Seuil contractuel | 5 s |
| Conformité observée | 100 % |

### Démonstration automatisée

Début : 18:00:19 UTC
Fin : 18:01:54 UTC
Durée : 95 secondes

Un trafic UDP de 50 Mbit/s a été généré sur LINK-A2.

Le débit moyen observé par l'exporter était
de 50,220 Mbit/s.

Après arrêt du générateur, le débit mesuré
est revenu à zéro.

La désactivation de LINK-A2 a été détectée
par l'exporter avec une transition de 1 à 0.

Les trois autres liens ont conservé leur connectivité.

La réactivation a permis de restaurer les sept
liens du laboratoire.

### Scripts disponibles

- network/scripts/start-platform.sh
- network/scripts/demo-r3.sh
- network/tests/check-platform.sh
- network/tests/test-api-contract.py
- network/tests/analyze-latency.py

### État d'avancement

Les fonctionnalités individuelles testées de R3
sont opérationnelles dans le laboratoire EC2.

### Travaux restants

- Tester la reprise après un véritable redémarrage EC2.
- Intégrer la topologie avec le cluster commun de R1.
- Raccorder l'exporter au Prometheus de R2.
- Synchroniser le générateur avec les scénarios R2.
- Intégrer l'API au moteur d'optimisation R4.
- Valider les résultats énergétiques collectifs.
- Enregistrer la vidéo de secours après intégration.

---

## Jalon 9 - Intégration entre R3 et R4

Date : 01/01/2027

Branche : feature/network

Commit précédent : dfa4cb6

### Objectif

Valider la communication entre le client réseau
du moteur d'optimisation R4 et l'API REST R3.

### Méthodologie

- Extraction du code de la branche feature/engine.
- Création d'un environnement Python indépendant.
- Utilisation du véritable NetworkClient de R4.
- Validation initiale en mode dry-run.
- Validation des commandes actives.
- Vérification des interfaces Linux.

### Résultats en lecture seule

- Connexion à FastAPI réussie.
- Découverte des quatre liens.
- Correspondance des routeurs et interfaces.
- Validation des identifiants.
- Protection des liens critiques.
- Blocage des modifications en mode dry-run.
- 8 tests réussis sur 8.

### Résultats des commandes actives

| Action | Temps |
|--------|-------|
| Désactivation | 1,210 s |
| Deuxième désactivation | 1,031 s |
| Réactivation | 1,234 s |
| Deuxième réactivation | 1,017 s |

### Bilan

- 8 tests actifs réussis sur 8.
- Temps moyen des actions de 1,123 seconde.
- Idempotence confirmée.
- Correspondance entre les états API et Linux.
- Maintien des autres interfaces opérationnelles.
- Restauration avec 0 % de perte ICMP.

### Limites

Le client réseau réel de R4 a été testé sur EC2.
La boucle complète de décision automatique reste
à valider avec la plateforme collective.

### Prochaines étapes

- Intégration avec les scripts de démarrage R1.
- Raccordement au Prometheus de R2.
- Intégration avec le cluster Kubernetes commun.

---

## Jalon 10 - Gestion du cycle de vie de la plateforme réseau

Date : 02/01/2027

Branche : feature/network

Commit précédent : 7a0850c

### Objectif

Préparer l'intégration de la composante réseau R3
avec les mécanismes de démarrage et d'arrêt de R1.

### Travaux réalisés

- Création de network/up.sh.
- Création de network/down.sh.
- Gestion des processus avec des fichiers PID.
- Vérification de l'identité des processus.
- Protection contre les démarrages multiples.
- Détection des interfaces virtuelles manquantes.
- Réparation de la topologie après redémarrage EC2.
- Conservation du laboratoire Kubernetes E4.

### Validation après redémarrage EC2

Après un arrêt de l'instance AWS, les conteneurs
Docker ont redémarré sans leurs interfaces virtuelles
de laboratoire.

Le script de démarrage a détecté cette anomalie.

La commande de réparation explicite a permis de
recréer la topologie et de restaurer les sept liens.

### Résultats expérimentaux

| Test | Résultat |
|------|----------|
| Détection des interfaces absentes | Réussi |
| Redéploiement Containerlab | Réussi |
| Restauration du maillage | 7/7 |
| Diagnostic global | 32/32 |
| Arrêt FastAPI | Réussi |
| Arrêt exporter | Réussi |
| Nettoyage des PID | Réussi |
| Redémarrage des services | Réussi |
| Idempotence du démarrage | Validée |
| Interfaces supervisées | 4/4 UP |

### Commandes disponibles

    bash network/up.sh
    bash network/down.sh
    bash network/scripts/start-platform.sh --repair-mesh

### État de l'intégration

Les points d'entrée attendus par R1 sont disponibles.

Le cycle des services a été validé sur un laboratoire
préexistant. Le déploiement collectif complet depuis
un environnement vierge reste à vérifier.

### Prochaines étapes

- Intégration avec Prometheus R2.
- Validation sur le cluster Kubernetes commun.
- Validation du cycle collectif Makefile.

---

## Jalon 11 - Intégration R3/R2 et validation Prometheus

Date : 02/01/2027

Branche : feature/network

Commit précédent : 6a2a5a1

### Objectif

Valider la compatibilité entre la composante réseau
R3 et le système de supervision prévu par R2.

### Travaux réalisés

- Analyse de la configuration Prometheus de R2.
- Diagnostic de la résolution DNS Kubernetes.
- Configuration personnalisée de CoreDNS sur E4.
- Résolution de host.k3d.internal.
- Développement du relais HTTP Metrics Gateway.
- Détection dynamique de la passerelle Docker.
- Intégration aux scripts de démarrage et d'arrêt.
- Gestion des trois processus avec fichiers PID.
- Validation de l'idempotence du démarrage.
- Déploiement de Prometheus dans Kubernetes.
- Collecte réelle des métriques réseau.
- Génération de trafic UDP avec iPerf3.
- Validation des changements d'état par PromQL.

### Environnement expérimental

| Composante | Configuration |
|-----------|---------------|
| Cluster | k3d e4-test |
| Prometheus | 3.17.0 |
| Namespace | r3-monitoring-test |
| Job | green-network |
| Cible | host.k3d.internal:9108 |
| Intervalle de collecte | 15 secondes |
| Routeurs FRRouting | 3 |
| Liens supervisés | 4 |

### Résultats de supervision

| Indicateur | Résultat |
|-----------|----------|
| Disponibilité de la cible | 1 |
| Interfaces supervisées | 4/4 |
| Diagnostic global | 32/32 |
| CPU Prometheus observé | 8m |
| RAM Prometheus observée | 39 MiB |

### Validation du trafic

| Mesure | Débit en Mbit/s |
|--------|-----------------|
| Cible | 50 |
| Mesure 1 | 50,222 |
| Mesure 2 | 50,223 |
| Mesure 3 | 50,221 |
| Mesure 4 | 50,218 |
| Moyenne | 50,221 |
| Écart relatif | 0,442 % |

### Validation du contrôle réseau

- Quatre interfaces initialement actives.
- Désactivation de LINK-A2 depuis FastAPI.
- Confirmation de l'état DOWN dans Linux.
- Détection du changement par Prometheus.
- Maintien des trois autres interfaces actives.
- Réactivation de LINK-A2.
- Détection du retour à l'état UP.
- Deux transitions détectées avec PromQL.
- Restauration de la connectivité sans perte.

### Conclusion

Les expériences confirment la capacité de la
composante R3 à exposer des métriques exploitables
depuis Prometheus dans Kubernetes.

La configuration respecte la cible de supervision
définie par R2.

Les essais ont été réalisés sur le cluster
expérimental indépendant E4.

### Prochaines étapes

- Validation sur la plateforme commune.
- Validation des dashboards Grafana avec R2.
- Intégration complète avec le moteur R4.
- Validation du démarrage collectif avec R1.
- Préparation de la démonstration finale.

---

## Jalon 12 - Corrélation automatique CPU et trafic réseau

Date : 02/01/2027

Branche : feature/network

Commit précédent : f4ca390

### Objectif

Adapter automatiquement le trafic de laboratoire
à la consommation CPU des nœuds Kubernetes,
conformément au contrat technique v1.2.

### Travaux réalisés

- Adaptation de network/up.sh au démarrage collectif R1.
- Analyse de la métrique CPU contractuelle de R2.
- Développement du contrôleur cpu-load.py.
- Validation des conversions CPU et débit.
- Vérification des entrées invalides.
- Création d'une charge Kubernetes expérimentale.
- Lecture de la consommation CPU via Metrics Server.
- Normalisation selon la capacité CPU du nœud.
- Adaptation automatique du trafic iPerf3.
- Application d'un seuil de variation de deux points.
- Mesure du débit réel avec Prometheus.
- Nettoyage automatique des ressources expérimentales.
- Conservation des résultats au format CSV.

### Résultats expérimentaux

| Indicateur | Résultat |
|------------|----------|
| Capacité CPU expérimentale | 2 CPU |
| Limite CPU du pod | 300m |
| Charge CPU stabilisée | 16 % |
| Débit cible | 16 Mbit/s |
| Débit mesuré au cycle 5 | 16,072 Mbit/s |
| Écart relatif au cycle 5 | 0,45 % |
| Cycles exécutés | 8/8 |
| Débit final | 0 Mbit/s |
| Interfaces opérationnelles | 4/4 |

### Analyse

Les variations de consommation CPU ont entraîné
une adaptation automatique du trafic UDP.

Un décalage temporel a été observé entre la modification
du débit et les mesures retournées par Prometheus.

Ce comportement est cohérent avec les intervalles
de collecte et les périodes de transition.

La suppression de la charge CPU a entraîné
l'arrêt automatique du trafic réseau.

### Limites expérimentales

La validation périodique utilise Metrics Server
sur le cluster indépendant E4.

La correspondance entre le nœud E4 et LINK-A2
est spécifique à cette expérience.

### Prochaines étapes

- Validation avec les métriques CPU réelles de R2.
- Validation du démarrage collectif avec R1.
- Intégration complète avec le moteur R4.
- Préparation de la démonstration et de la vidéo.

---

## Jalon 13 - Reproductibilité et préparation de la livraison R3

Date : 02/01/2027

Branche : feature/network

Commit précédent : 3823a04

### Objectif

Préparer la livraison de la composante réseau R3
et faciliter son installation par les autres membres
de l'équipe.

### Travaux réalisés

- Audit de conformité avec le contrat technique v1.2.
- Analyse des branches R1, R2 et R4.
- Vérification des dépendances Python.
- Restauration du laboratoire après redémarrage AWS.
- Restauration de l'environnement expérimental E4.
- Adaptation des commandes sudo non interactives.
- Création du script install.sh.
- Vérification des dépendances système.
- Validation des versions Python déclarées.
- Installation dans un environnement virtuel temporaire.
- Exécution automatisée des tests unitaires.
- Rédaction du README général de la composante réseau.

### Validation de la reproductibilité

| Test | Installation existante | Installation temporaire |
|------|-------------------------|--------------------------|
| Dépendances Python | Conforme | Conforme |
| Tests API | 12/12 | 12/12 |
| Tests Exporter | 12/12 | 12/12 |
| Résultat | Réussi | Réussi |

### Validation de la récupération

| Indicateur | Résultat |
|------------|----------|
| Diagnostic global | 32/32 |
| Liens du maillage | 7/7 |
| Interfaces supervisées | 4/4 |
| Connectivité E4 bidirectionnelle | 10/10 |
| Perte de paquets E4 | 0 % |
| Nœuds Kubernetes Ready | 2/2 |
| Cible Prometheus disponible | Oui |

### Livrables

- network/install.sh
- network/README.md
- Scripts de configuration et de validation E4/E6

### Conclusion

Les dépendances Python ont été réinstallées avec succès
dans un environnement isolé.

Les 24 tests unitaires ont réussi dans les deux
environnements Python.

La plateforme réseau a également été restaurée après
un arrêt et un redémarrage de l'instance EC2.

### Prochaines étapes

- Création de la Pull Request R3.
- Déploiement sur l'infrastructure commune.
- Validation des scénarios collectifs.
- Préparation du rapport et de la vidéo de démonstration.
