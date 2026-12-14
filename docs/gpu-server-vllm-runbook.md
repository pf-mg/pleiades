# Runbook: a Linux GPU server with vLLM as a worker

Steps to connect a Linux server with four NVIDIA H200 GPUs (141 GB each) to the gateway as a cluster worker, with vLLM as the runtime. Written for task 19.3 of the `pleiades-gateway` spec, before access to the server was granted, so nothing here has been run on that machine yet. Check each step against the real host and update this page.

The worker opens one outbound WebSocket to the worker port (4001) of the gateway and listens on no port. vLLM listens on `127.0.0.1` only. The server needs no inbound firewall rule for Pleiades.

## 1. Before you start

- Root access on the server, and an outbound route to `http://<SERVER_HOST>:4001` (test with `curl -s http://<SERVER_HOST>:4001/health`). If the network uses an HTTP proxy, set `HTTPS_PROXY`/`HTTP_PROXY` for the service. The worker uses the proxy only for the gateway and never for the local runtime.
- The NVIDIA driver installed, and `nvidia-smi` lists the four GPUs. The driver must support the CUDA version of the vLLM wheel you install (see the vLLM installation guide for the current requirement).
- Disk for the model weights: plan on the full size of every model you will allocate, plus room for the vLLM and Hugging Face caches.
- `uv` installed (<https://docs.astral.sh/uv/>). Neither the worker nor vLLM is installed with `pip`.
- A copy of this repository on the server (`git clone`), at the commit that runs in production.
- An administrator account on the panel, to create the registration code and to approve and allocate models.

## 2. Install vLLM

Keep vLLM in its own virtual environment, outside the worker one, so the two can be updated apart.

```sh
sudo install -d -m 0755 /opt/vllm
sudo uv venv --python 3.12 /opt/vllm/venv
sudo uv pip install --python /opt/vllm/venv/bin/python vllm --torch-backend=auto
/opt/vllm/venv/bin/vllm --version
```

Check that vLLM sees the GPUs with a small model on a free port of the loopback, then stop it:

```sh
/opt/vllm/venv/bin/vllm serve <SMALL_MODEL_ID> --host 127.0.0.1 --port 8001 --api-key "$(openssl rand -hex 32)"
```

## 3. Install the worker

Create a registration code in the panel (or `POST /pleiades/admin/workers/registration-codes` on the admin port with an administrator credential). A code from the panel has no owner, so the worker serves the whole cluster.

```sh
sudo worker/install/install.sh --server http://<SERVER_HOST>:4001 --code pld_rc_<CODE> --runtime vllm
```

The script creates the service user `pleiades-worker`, the code in `/opt/pleiades-worker`, the state in `/var/lib/pleiades-worker` (also the home directory of the service user, so the Hugging Face cache lands there), the environment file `/etc/pleiades-worker/worker.env` and the systemd unit `pleiades-worker`. The worker name is the machine name unless `--name` is given. The token is stored in the state directory and never printed.

Then add the vLLM settings to `/etc/pleiades-worker/worker.env` (mode 0640, owner `root:pleiades-worker`):

```sh
PLEIADES_VLLM_COMMAND=/opt/vllm/venv/bin/vllm
PLEIADES_MODEL_SOURCES=huggingface.co
PLEIADES_VLLM_START_TIMEOUT=1800
PLEIADES_MAX_CONCURRENCY=32
```

`install.sh` rewrites this file when it is run again with `--runtime`, `--models`, `--ollama-url` or `--vllm-url`. Add these lines again after such a run. Restart and follow the log:

```sh
sudo systemctl restart pleiades-worker
journalctl -u pleiades-worker -f
```

The worker appears in the panel under the cluster page, online, with its four GPUs and their VRAM.

## 4. Choose how vLLM runs

**Managed by the allocation (recommended).** An administrator allocates models to the worker in the panel. For each model the worker starts one `vllm serve` process on `127.0.0.1`, on a free port, with a random API key and the `vllm_args` of the model profile. Only the arguments in `VLLM_ARGUMENTS` of `worker/cli/allocation.py` are accepted (`tensor_parallel_size`, `gpu_memory_utilization`, `max_model_len`, `max_num_seqs` and a few others). The server cannot change the host, the key or load custom code. A model that leaves the allocation stops its process. Downloads only come from `PLEIADES_MODEL_SOURCES`.

**A vLLM service you run yourself.** Run `vllm serve` as its own systemd unit on `127.0.0.1:8001` with `--api-key`, and set `PLEIADES_VLLM_URL=http://127.0.0.1:8001` and `PLEIADES_VLLM_API_KEY=<KEY>` in `worker.env`. The worker announces every model of that server. This mode serves one vLLM server per worker.

**Known limit.** The managed processes do not pin GPUs (no `CUDA_VISIBLE_DEVICES` per model). Every process sees the four GPUs, so two models fit only when they share the GPUs: give each one `tensor_parallel_size: 4` and a `gpu_memory_utilization` whose sum stays below about 0.9 (for example 0.45 and 0.45). Pinning a model to a subset of the GPUs needs a change in the worker. Record it as a follow-up if the chosen models need it.

## 5. Profile, approve and allocate each model

For each candidate model:

1. Write its profile in the panel (catalog page) before allocating it, because the allocation checks the VRAM of the profile against the free VRAM of the worker:
   - `vram_gb`: `{"vllm": <GB>}` for the whole model with its KV cache at the chosen `max_model_len`, summed over the GPUs it uses.
   - `vllm_args`: for example `{"tensor_parallel_size": 4, "gpu_memory_utilization": 0.9, "max_model_len": 32768}`.
   - `context_window` equal to `max_model_len`, the capabilities (`vision`, `tools`, `reasoning`) the model really has, a provisional `tier` and `multiplier: 1`.
2. Allocate it to the worker (`PUT /pleiades/admin/workers/<WORKER_ID>/allocation` with `{"models": [{"model": "<MODEL_ID>", "runtime": "vllm"}]}`). A refused allocation answers 409 with the required and the available VRAM. The first start downloads the weights and can take many minutes.
3. Approve it (`available`) only after it answers a chat request and the benchmark below ran.

## 6. Measure

Run the benchmark on the server, as the service user, with the levels that make sense for a shared GPU server:

```sh
sudo runuser -u pleiades-worker -- env PYTHONPATH=/opt/pleiades-worker/app \
  PLEIADES_WORKER_HOME=/var/lib/pleiades-worker /opt/pleiades-worker/venv/bin/python -m cli \
  benchmark <MODEL_ID> --levels 1,4,16,32
```

Or ask for it from the panel (`POST /pleiades/admin/workers/<WORKER_ID>/benchmarks` with `{"model": "<MODEL_ID>"}`). The worker runs it when no job is in progress and sends the result to the server. Results appear on the benchmark page. Then set `PLEIADES_MODEL_CONCURRENCY` (`<MODEL_ID>=<N>,...`) to the highest level that kept an acceptable time to first token, and restart the worker.

## 7. Check end to end

1. `GET /v1/models` through Rocket Web lists `auto` first and the new models.
2. A chat with each new model and one with `auto` answers, and the panel shows the job on the new worker.
3. The quota page counts the use under the e-mail of the person who chatted.
4. `pleiades-worker status` (as in step 6, with `status`) shows the worker connected.

## 8. Remove or replace

- Stop serving: remove the models from the allocation in the panel. Their processes stop. The weights stay on the disk.
- Remove the service: `sudo worker/install/install.sh --uninstall` (the registration and `worker.env` stay).
- Revoke the registration: run `unregister` as the service user (as in step 6). A new registration needs a new code.
