# Pleiades infrastructure

Survey done over SSH on 2026-12-01. The only changes made on the server were the removal of the legacy-app project (see "Changes").

## Summary

- One server hosts Pleiades: the VM `<SERVER_HOSTNAME>` (<SERVER_IP>). It coordinates jobs and runs no models.
- The VM has no GPU (only the virtual Hyper-V video adapter).
- Pleiades Server does not store GPU data for nodes: there is no GPU, VRAM or hardware field in the database or code.
- One real node is registered (`<WORKSTATION_IP>:7842`). It is offline: last heartbeat on 2026-07-25 and the port refuses connections. The other 6 registered nodes are test runs.
- The developer PC (<DEV_PC_IP>) has an NVIDIA GeForce RTX 5070 (12 GB) with Ollama on `127.0.0.1:11434` and 5 models. It is not yet a worker.
- The work inference server runs vLLM with Qwen3.6-35B on port 18001, using GPUs 4 to 7 of a machine with at least 8 GPUs. Its address is not yet documented.

## Diagram

```mermaid
flowchart LR
    subgraph users["Users and apps"]
        pc["Developer PC<br/><DEV_PC_IP><br/>RTX 5070 12 GB"]
        rocket["Rocket desktop client"]
    end

    subgraph vm["VM <SERVER_HOSTNAME> (Hyper-V, Debian 13)<br/>4 vCPU, 5.8 GB RAM, 119 GB disk, no GPU"]
        direction TB
        eth1["eth1 <SERVER_IP>/25<br/>internal network"]
        eth0["eth0 <SERVER_IP_ETH0>/24<br/>default route"]
        subgraph pl["Docker: pleiades-v0"]
            ps["pleiades-server :8000"]
            redis["redis :6379 (unused)"]
        end
        ps --- redis
    end

    subgraph gpu["Inference"]
        n1["node-4544dc56<br/><WORKSTATION_IP>:7842<br/>OFFLINE since 2026-07-25"]
        vllm["Work vLLM server<br/>Qwen3.6-35B :18001<br/>4 of 8+ GPUs in use"]
    end

    pc -->|"HTTP :8000, SSH :22"| eth1
    rocket -->|"API"| ps
    n1 -. "heartbeat / jobs" .-> ps
    eth0 --> gw0["Gateway <GATEWAY_ETH0><br/>default route"]
    eth1 --> gw1["Gateway <GATEWAY_ETH1><br/>10/8, 172.16/12, 192.168/16"]
```

## Server `<SERVER_HOSTNAME>`

| Item | Value |
|---|---|
| SSH user | `vps` |
| OS | Debian 13 (trixie), kernel 6.12 |
| Virtualization | Hyper-V |
| CPU / RAM / disk | 4 vCPU, 5.8 GB, 119 GB (about 5% used) |
| GPU | none |
| Pleiades folder | `/home/vps/pleiades-v0` |
| Backups | `/home/vps/backups` (legacy-app configuration and database dump) |

### Why there are two network interfaces

They are two virtual NICs of the same VM, attached to different networks, not to the same network:

| Interface | Address | Probable role |
|---|---|---|
| `eth0` | `<SERVER_IP_ETH0>/24` | Default network. Holds the default route via `<GATEWAY_ETH0>` (outbound traffic). |
| `eth1` | `<SERVER_IP>/25` | Internal network. Reaches the private ranges (RFC 1918) via `<GATEWAY_ETH1>`. |

The address used for SSH, `<SERVER_IP>`, belongs to `eth1`. Containers listening on `0.0.0.0` answer on both interfaces. New services must publish ports on `eth1` only. The exact role of each network must be confirmed with the infrastructure team.

## Services on the server

| Project | Container | Port | Notes |
|---|---|---|---|
| Pleiades | `pleiades-v0-pleiades-server-1` | 8000 | Up for 4 months. API docs at `/docs`. |
| Pleiades | `pleiades-v0-redis-1` | 6379 | No code uses it. Exposed on `0.0.0.0`. To be removed. |

Pleiades Server stores data in SQLite at `/home/vps/pleiades-v0/data/pleiades.db`.

## Changes

- 2026-12-01: the legacy-app project was removed at the owner's request (production runs on another server). Containers, network, images, volume and the project folder were deleted. A verified backup was kept in `/home/vps/backups`: `legacy-app-project-*.tgz` (configuration and code) and `legacy-app-pg-*.sql.gz` (dump of its databases). Ports 80, 5432 and 8080 are free again.

## Accessing Pleiades

- Interactive API documentation: <http://<SERVER_IP>:8000/docs>
- Health check: <http://<SERVER_IP>:8000/health>
- `/` returns 404 because the server has no web interface.
- `/admin/*` routes require the `PLEIADES_ADMIN_API_KEY` from the server `.env`.

## Registered nodes

| node_id | Name | Local API address | Last heartbeat | Status |
|---|---|---|---|---|
| node-4544dc56 | pleiades-node-local | `http://<WORKSTATION_IP>:7842` | 2026-07-25 | Offline, the only real node |
| node-7f3ade41 | pleiades-node-local | `http://127.0.0.1:7842` | 2026-06-26 | Test |
| node-a916be31, node-b943618c, node-2cd74b28, node-c39f32eb, node-560316d7 | pleiades-harness | (empty) | 2026-06-26 to 2026-08-25 | Automated tests |

No model is available for inference today because no node is active.

## Registered applications

| Application | Type | Limit |
|---|---|---|
| PLEIADES | dashboard_demo | 60 req/min, 3 concurrent jobs |
| demo-app | external | 60 req/min, 3 concurrent jobs |
| pleiades-node-console-* (2) | node_console | 30 req/min, 1 job |

## Open items

1. GPU inventory: host names, IPs, GPU models and VRAM of every machine with a graphics card, including the address of the work vLLM server.
2. Node `<WORKSTATION_IP>`: the host answers but the node process is not running.
3. Redis (6379) listens on all interfaces and has no use: remove it.
