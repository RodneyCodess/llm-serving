# llm-serving

Self-hosting an open-weight LLM on rented GPU infrastructure and measuring what it actually costs and how fast it actually goes. The companion to [agent-from-scratch](https://github.com/RodneyCodess/agent-from-scratch) — that project consumes an inference API, this one is the thing serving it.

**Status:** Weeks 1–3 done. Endpoint serving, containerized deployment on EC2, and load-tested across two providers. Week 4 (cost analysis and gateway) remaining.

## What was built

Qwen2.5-7B-Instruct served through vLLM, containerized, and deployed on two providers so the results could be compared directly: RunPod (RTX 3090 and RTX 4090) and AWS EC2 (`g5.xlarge`, A10G). Load tested with `locust` at 1, 10, 100, and 300 concurrent users against both.

| File | |
|---|---|
| `Dockerfile` | Three lines on top of `vllm/vllm-openai` — sets `HF_HOME` and the model/config as CMD args |
| `locustfile.py` | One task, fixed prompt, `max_tokens=100`, no wait time |
| `runpod-run.log`, `aws-run.log` | vLLM server logs from both load tests |

## Running it

```bash
docker build -t llm-serving .
docker run -d --gpus all -p 8000:8000 -v ~/hf-cache:/workspace/hf --name vllm llm-serving
docker logs -f vllm
```

```bash
curl http://<host>:8000/v1/models
locust -f locustfile.py --host http://<host>:8000
```

The base image sets `ENTRYPOINT ["vllm", "serve"]`, so the Dockerfile's `CMD` holds only the model name and flags. Weights are not baked into the image — a 15GB image is slow to build, slow to push, and forces a full rebuild on every config change. The volume mount at `HF_HOME` means they download once and persist across container restarts.

## Results

Same model, same config, same load generator. 100 output tokens per request.

| Users | RunPod RTX 4090 ($0.74/hr) | AWS A10G g5.xlarge (~$1.00/hr) |
|---|---|---|
| 1 | 1,800 ms · 0.5 RPS | 3,400 ms · 0.3 RPS |
| 10 | 1,900 ms · 5.0 RPS | 3,500 ms · 3.0 RPS |
| 100 | 2,400 ms · 42.8 RPS | 4,400 ms · 20.0 RPS |
| 300 | 6,800 ms · 72.1 RPS | 9,400 ms · 25.6 RPS |

Peak measured throughput: **~4,280 tokens/sec** on the 4090 at 100 concurrent users (42.8 RPS × 100 tokens), the last point before queuing begins.

### KV cache across three GPUs

| GPU | Usable VRAM | KV cache | Max concurrency @ 8192 ctx |
|---|---|---|---|
| RTX 3090 | 24 GB | 95,376 tokens | 11.64x |
| RTX 4090 | 24 GB | — | — |
| A10G | 22.06 GB | 69,568 tokens | 8.49x |

Model weights occupy 15.54 GiB regardless of card. Everything left over becomes KV cache, so the A10G's 2 GB VRAM deficit costs 27% of its concurrency budget — the shortfall comes out of cache, not out of weights.

## Findings

**Throughput plateaus at 256 concurrent requests, and it is a software limit.** At 300 users both providers logged `Running: 256 reqs` with the remainder queued — the 4090 with 244 waiting, the A10G with 44. Identical ceiling on different GPUs with different VRAM and different KV cache sizes. This is vLLM's `--max-num-seqs` default, not a hardware constraint. Raising it is an untested tuning lever.

**Continuous batching is close to free up to the ceiling.** On the 4090, going from 1 to 100 concurrent users raised throughput 86x (0.5 → 42.8 RPS) while median latency rose 33% (1,800 → 2,400 ms). Requests are folded into the same forward passes, so a hundred users cost barely more wall-clock time than one.

**Past the ceiling, latency rises and throughput does not.** From 100 to 300 users on the 4090, RPS rose 68% while median latency nearly tripled. The extra users bought queue time, not service.

**A consumer GPU on a budget provider beat a datacenter GPU on AWS on both axes.** The 4090 was 1.8x faster at every concurrency level below saturation and 2.8x faster at 300 users, for 74% of the hourly cost — roughly 3.8x better throughput per dollar. The A10G is a lower-bandwidth card, and single-stream inference is bandwidth-bound.

**Degradation under saturation is not proportional.** The A10G tracked at a constant 1.8x slower up to 100 users, then fell to 2.8x slower at 300. The constant-factor relationship breaks exactly at the ceiling: once queuing starts, the slower card drains its queue more slowly and compounds the gap. Its p95 at 300 users was 17,000 ms against a 9,400 ms median — a spread the 4090 never showed.

**The concurrency figure vLLM reports at startup is worst-case.** It divides KV cache by `--max-model-len`, assuming every request uses the full context window. Real requests here were ~130 tokens, so actual cache capacity was in the hundreds of requests and `--max-num-seqs` bound first. The startup number is a floor, not a prediction.

**RunPod pods cannot run Docker.** Pods are themselves containers, and `dockerd` fails with a permissions error even as root — an unprivileged container lacks the kernel capabilities Docker needs, and only the host operator can grant them. Containerized deployment required a real VM, which is what forced the move to EC2.

**The base image's ENTRYPOINT silently doubles the command.** `vllm/vllm-openai` sets `ENTRYPOINT ["vllm", "serve"]`, so a `CMD` of `["vllm", "serve", "model", ...]` resolves to `vllm serve vllm serve model`. `docker inspect --format='{{.Config.Entrypoint}}'` is worth running before writing any `CMD` against an unfamiliar base image.

## Known limitations

- **No authentication on the endpoint.** Port 8000 was restricted by security group to a single IP; there is no API key, no rate limiting, and no per-caller accounting. The week 4 gateway is the fix.
- **`--max-num-seqs` was never raised.** The 256 ceiling is identified but untested — raising it to 512 would show whether throughput improves or whether compute saturation is close behind.
- **`gpu_memory_utilization` left at default.** vLLM reported that `--kv-cache-memory=4887981568` would give 4.55 GiB of cache instead of 3.72 on the A10G, a free ~22% concurrency increase. Not tried.
- **The RunPod tests ran through a proxy in `eu-cz-1`**, adding roughly 180 ms of network round-trip from the US; the AWS tests hit `us-east-2` directly. Absolute latencies are not perfectly comparable, though the ratios between them are consistent across all four load levels.
- **`max_tokens=100` on a prompt that wants far more.** Every request is truncated mid-generation, which makes the work per request identical and the numbers clean, but it does not resemble real traffic where output lengths vary.
- No autoscaling, no graceful shutdown handling, no Prometheus scraping. vLLM exposes `/health` and `/metrics` already; nothing consumes them yet.

## Roadmap

- **Week 4** — cost per 1M tokens from GPU-hour ÷ measured throughput, compared against hosted API pricing, with break-even utilization. A minimal gateway with API key auth and rate limiting. And running the 25-task eval suite from `agent-from-scratch` against this endpoint to compare a self-hosted 7B against a frontier model on agentic tool use.
