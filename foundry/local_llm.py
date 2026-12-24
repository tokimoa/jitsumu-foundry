"""ローカルLLM生成の共通ヘルパー（harmony形式対応）。

gpt-oss系（harmony形式）はjitsumu-benchのW4実測で確立した扱いが必要:
- greedyだと分析チャンネルが反復ループに陥る → OpenAI推奨のtemp=1.0/top_p=1.0＋シード固定
- 出力は `<|channel|>final` の中身だけを採点対象にする（analysis=思考の除去）
- 思考が生成枠を消費するため、max_tokensは8192を確保する
"""

from __future__ import annotations

import re


def generate_text(
    model, tokenizer, prompt: str, max_tokens: int = 1024, sample: bool = False, seed: int = 42
) -> str:
    """既定はgreedy（champion計測の再現性を保つ）。

    sample=Trueで反復信頼性計測用のサンプリング（temp=0.7/top_p=0.95）に切り替える。
    反復ごとにseedを変えることで「同じ入力でのばらつき」を測れる（pass^k用）。
    harmony系（gpt-oss）は元々サンプリング必須なので、その設定を優先する。
    """
    from mlx_lm import generate

    chat = tokenizer.apply_chat_template(
        [{"role": "user", "content": prompt}],
        add_generation_prompt=True,
        tokenize=False,
        enable_thinking=False,
    )
    sampler = None
    if "<|channel|>" in chat or "<|start|>" in chat:  # harmony形式（gpt-oss系）
        import mlx.core as mx
        from mlx_lm.sample_utils import make_sampler

        mx.random.seed(seed)
        sampler = make_sampler(temp=1.0, top_p=1.0)
        max_tokens = max(max_tokens, 8192)
    elif sample:
        import mlx.core as mx
        from mlx_lm.sample_utils import make_sampler

        mx.random.seed(seed)
        sampler = make_sampler(temp=0.7, top_p=0.95)
    text = generate(model, tokenizer, prompt=chat, max_tokens=max_tokens, verbose=False, sampler=sampler)
    text = re.sub(r"<think>.*?(?:</think>|$)", "", text, flags=re.DOTALL).strip()
    if "<|channel|>" in text:
        finals = re.findall(
            r"<\|channel\|>\s*final\s*(?:<\|constrain\|>\s*\w+\s*)?<\|message\|>(.*?)(?:<\|return\|>|<\|end\|>|$)",
            text,
            flags=re.DOTALL,
        )
        if finals:
            text = finals[-1].strip()
    return text
