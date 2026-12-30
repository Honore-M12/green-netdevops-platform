# Infrastructure R1

The cluster is named green and contains one server and three agents.
The Docker limits are 1 CPU and 2 GiB RAM per node. The server and
agent-0 are protected. The Python node driver belongs to R1 and is
called by the host-side optimizer.

## Local commands

Run from the repository root with Bash, Make, Docker, k3d, kubectl and Python 3.

- `make up`: create or start the minimal cluster and deploy available apps.
- `make test`: check the deployed applications and the node-driver unit tests.
- `make reset`: restore the cluster and call the R3 link-reset endpoint.
- `make down`: stop the green cluster, retaining its data.
- `make engine`: launch the R4 host process.
- `make scenario-a`, `make scenario-b`, `make scenario-c`: run R2 scenarios.

Coordinate reset, down and scenario runs with the team. E5 is a controlled
node-cycle experiment and needs coordination with R3/R4.
The standalone `make test-node-cycle` requires `E5_STANDALONE=1` and must
only be used before the network lab is integrated.
`make test-e1` checks the application and monitoring endpoints after R2
has deployed monitoring. Record observed results in `docs/tests/`.

## Integration status

PostgreSQL is handled separately by its owner. The full application test
expects the team's manifest at `apps/db.yaml` and a Deployment named `db`.
No PostgreSQL manifest is included in this R1 commit.

The startup and deployment hooks in `infra/scripts/integrate.sh` and
`infra/scripts/deploy.sh` are proposed paths for R2/R3. Confirm them with the
owners. Monitoring, network, scenario and engine integration still require
their respective deliveries. The CI and manual deployment workflows are
starting points. Full CI/CD requirements and workstation E1/E5 checks remain
to be validated.
