"""実測とオフライン演習で共用する回帰判定。"""

EPS = 0.02  # これを超える主要指標の低下でFAIL


def compare(champion: dict, challenger: dict) -> tuple[bool, list[str]]:
    lines, ok = [], True
    for key in sorted(set(champion) | set(challenger)):
        ch, cl = champion.get(key), challenger.get(key)
        if ch is None:
            lines.append(f"  {key}: championに無い（新規）")
            continue
        if not cl:
            # championにあったpack/モデルがchallengerで消えた＝計測欠落。FAIL扱い
            ok = False
            lines.append(f"  FAIL {key}: challengerに無い（計測欠落）")
            continue
        for metric in sorted(set(ch) | set(cl)):
            a, b = ch.get(metric), cl.get(metric)
            if a is None:
                continue  # championで未計測の指標は比較対象外
            if b is None:
                # championにあった指標がchallengerで欠けた＝カバレッジ後退。FAIL
                ok = False
                lines.append(f"  FAIL {key}.{metric}: {a:.3f} -> 欠落")
                continue
            delta = b - a
            if delta < -EPS:
                ok = False
                lines.append(f"  FAIL {key}.{metric}: {a:.3f} -> {b:.3f} ({delta:+.3f})")
            elif abs(delta) > 1e-9:
                lines.append(
                    f"  {'improve' if delta > 0 else 'warn  '} {key}.{metric}: {a:.3f} -> {b:.3f} ({delta:+.3f})"
                )
    return ok, lines
