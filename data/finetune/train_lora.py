"""LoRA-дообучение Qwen3-4B-Instruct-2507 на датасете проекта (шаг 5).

Запуск (окружение Unsloth Studio, уже содержит torch+unsloth+CUDA):
    C:\\Users\\ryzen-admin\\.unsloth\\studio\\unsloth_studio\\Scripts\\python.exe N:\\finetune\\train_lora.py

Вход:  C:\\DevProjects\\llm-developer-project-455\\data\\finetune\\dataset.jsonl
       (chat-формат: system/user/assistant(tool_calls)/tool...)
Выход: N:\\finetune\\qwen3-4b-ft\\adapter (LoRA), merged (bf16), gguf (Q8_0)

Маска loss: обучаемся только на финальном assistant-сообщении записи
(prompt-часть = все сообщения кроме последнего, рендер шаблоном чата).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

BASE_MODEL = "Qwen/Qwen3-4B-Instruct-2507"  # HF-веса (safetensors); GGUF напрямую не тренируется
TOKENIZER_MODEL = "Qwen/Qwen3-4B-Instruct-2507"  # v2: оригинальный шаблон Qwen (НЕ unsloth): без <think>-префикса
DATASET = Path(r"C:\DevProjects\llm-developer-project-455\data\finetune\dataset.jsonl")
OUT = Path(r"N:\finetune\qwen3-4b-ft2")
MAX_SEQ = 4096
EPOCHS = 2
LR = 1e-4


def to_ids(out) -> list[int]:
    if isinstance(out, dict):
        ids = out["input_ids"]
    elif hasattr(out, "input_ids"):
        ids = out.input_ids
    else:
        ids = out
    if ids and isinstance(ids[0], list):
        ids = ids[0]
    return list(ids)


def main() -> None:
    import torch
    from datasets import Dataset
    from transformers import AutoTokenizer, DataCollatorForSeq2Seq, Trainer, TrainingArguments

    from unsloth import FastLanguageModel

    OUT.mkdir(parents=True, exist_ok=True)
    records = [json.loads(l) for l in DATASET.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"dataset: {len(records)} записей из {DATASET}", flush=True)

    model, _ = FastLanguageModel.from_pretrained(
        model_name=BASE_MODEL,
        max_seq_length=MAX_SEQ,
        load_in_4bit=True,
    )
    # v2: рендер и сохранение — с оригинальным токенизатором/шаблоном Qwen,
    # как в базовом GGUF, который крутит LM Studio. Unsloth-шаблон добавляет
    # <think></think> перед финальным ответом — v1 на нём сломался.
    tokenizer = AutoTokenizer.from_pretrained(TOKENIZER_MODEL)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    rows, skipped, unmasked = [], 0, 0
    for rec in records:
        msgs = rec["messages"]
        full = to_ids(tokenizer.apply_chat_template(msgs, tokenize=True, add_generation_prompt=False))
        prompt = to_ids(tokenizer.apply_chat_template(msgs[:-1], tokenize=True, add_generation_prompt=True))
        if len(full) > MAX_SEQ:
            skipped += 1
            continue
        if full[: len(prompt)] == prompt and len(prompt) < len(full):
            labels = [-100] * len(prompt) + full[len(prompt):]
        else:  # шаблон не дал строгого префикса — учимся на всей записи
            labels = list(full)
            unmasked += 1
        rows.append({"input_ids": full, "labels": labels})
    print(f"tokenized: {len(rows)} (пропущено >{MAX_SEQ}: {skipped}, без маски: {unmasked})", flush=True)
    lens = sorted(len(r["input_ids"]) for r in rows)
    print(f"токенов в записях: min={lens[0]} median={lens[len(lens)//2]} max={lens[-1]}", flush=True)

    model = FastLanguageModel.get_peft_model(
        model,
        r=16,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_alpha=32,
        lora_dropout=0.0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=3407,
    )

    ds = Dataset.from_list(rows)
    collator = DataCollatorForSeq2Seq(tokenizer, padding=True, label_pad_token_id=-100)
    args = TrainingArguments(
        output_dir=str(OUT / "trainer"),
        per_device_train_batch_size=2,
        gradient_accumulation_steps=4,
        num_train_epochs=EPOCHS,
        learning_rate=LR,
        lr_scheduler_type="cosine",
        warmup_ratio=0.03,
        bf16=True,
        logging_steps=2,
        save_strategy="no",
        report_to=[],
        seed=3407,
        optim="adamw_torch",
        weight_decay=0.0,
        remove_unused_columns=False,
    )
    trainer = Trainer(model=model, args=args, train_dataset=ds, data_collator=collator)
    result = trainer.train()
    print(f"train done: {result.metrics}", flush=True)

    adapter_dir = OUT / "adapter"
    model.save_pretrained(str(adapter_dir))
    tokenizer.save_pretrained(str(adapter_dir))
    print(f"adapter -> {adapter_dir}", flush=True)

    merged_dir = OUT / "merged"
    model.save_pretrained_merged(str(merged_dir), tokenizer, save_method="merged_16bit")
    print(f"merged bf16 -> {merged_dir}", flush=True)

    # GGUF делается отдельным шагом из merged/ через llama.cpp convert_hf_to_gguf.py
    # + llama-quantize Q8_0 (один мердж, оригинальный шаблон в метаданных GGUF).
    print(f"merged готов: {merged_dir} — конвертация в GGUF отдельным шагом (llama.cpp)", flush=True)
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    main()
