FROM vllm/vllm-openai:latest

WORKDIR /workspace

ENV HF_HOME=/workspace/hf

EXPOSE 8000

CMD ["Qwen/Qwen2.5-7B-Instruct", "--max-model-len", "8192"]
