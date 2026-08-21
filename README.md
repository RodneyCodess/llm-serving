# llm-serving

Self-hosting an open-weight LLM on rented GPU infrastructure and measuring what it actually costs and how fast it actually goes. The companion to [agent-from-scratch](https://github.com/RodneyCodess/agent-from-scratch) — that project consumes an inference API, this one is the thing serving it.

**Status:** Week 1 of 4. Working endpoint. Containerization, load testing, and cost analysis to come.

## Current setup

| | |
|---|---|
| GPU | RTX 3090, 24GB VRAM, 350W TDP |
| Provider | RunPod, $0.50/hr, `eu-cz-1` |
| Host | 32 vCPU AMD EPYC 7C13, 125GB RAM |
| Model | Qwen/Qwen2.5-7B-Instruct (~15GB bf16) |
| Server | vLLM 0.27.1, `--max-model-len 8192` |

Weights live at `/workspace/.cache/huggingface` — a network volume, so they survive a pod restart rather than re-downloading 15GB each session.

(EngineCore pid=4680) INFO 08-21 15:06:31 [kv_cache_utils.py:2235] GPU KV cache size: 95,376 tokens
(EngineCore pid=4680) INFO 08-21 15:06:31 [kv_cache_utils.py:2236] Maximum concurrency for 8,192 tokens per request: 11.64x

## Running it

On the pod:

```bash
pip install vllm
vllm serve Qwen/Qwen2.5-7B-Instruct --max-model-len 8192
```

The pod was created without port 8000 exposed, so it's reached over an SSH tunnel from the laptop:

```bash
ssh -L 8000:localhost:8000 root@<pod-ip> -p <port> -i ~/.ssh/id_ed25519
```

Then from a second local shell:

```bash
curl http://localhost:8000/v1/models

curl http://localhost:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model": "Qwen/Qwen2.5-7B-Instruct",
       "messages": [{"role": "user", "content": "Say hello in exactly five words."}],
       "max_tokens": 50}'
```

vLLM serves an OpenAI-compatible API, which means an existing agent can be pointed at it by changing a base URL and a model string rather than any application code.

## Notes

**Serverless is the wrong product for this.** RunPod's Serverless endpoints wrap vLLM in a managed autoscaler that hides the GPU. That defeats the point — you can't tune batching parameters you can't reach, and cost-per-token needs a known hourly rate rather than an autoscaling bill. Pods, not Serverless.

**The SSH tunnel is a stopgap.** It multiplexes all traffic over one TCP connection, which will distort concurrency measurements under load. Week 3 needs the pod redeployed with 8000 exposed directly.

**Nothing authenticates the endpoint.** Exposing 8000 publicly would let anyone run inference on a GPU billed to me. The week 4 gateway (API key auth, rate limiting) is the fix.

## Roadmap

- **Week 2** — Dockerfile, deploy to AWS with GPU, health checks and graceful shutdown, a documented scaling plan.
- **Week 3** — request logging, latency/token/error metrics, load testing with `locust` or `k6`, and a measured latency-versus-throughput curve across batching parameters.
- **Week 4** — cost per 1M tokens (GPU-hour ÷ measured throughput) against hosted API pricing, plus a minimal auth/rate-limiting gateway. Also: run the 25-task eval suite from `agent-from-scratch` against this endpoint and compare the pass rate to a frontier model.
