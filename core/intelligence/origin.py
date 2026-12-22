"""Multi-indicator origin analysis: country lift, 24h UTC timezones, language, cohorts, and campaign geo-mix."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from core.geo_codes import ISO2_TO_COUNTRY, normalize_country_code
from core.text import parse_iso_datetime, strip_trailing_video_id

# Approximate standard UTC offsets for major countries (used solely for plausibility checks)
_COUNTRY_APPROX_UTC_OFFSET: dict[str, int] = {
    "US": -6,
    "CA": -6,
    "MX": -6,
    "BR": -3,
    "AR": -3,
    "CL": -4,
    "CO": -5,
    "GB": 0,
    "IE": 0,
    "PT": 0,
    "DE": 1,
    "AT": 1,
    "CH": 1,
    "FR": 1,
    "NL": 1,
    "BE": 1,
    "ES": 1,
    "IT": 1,
    "PL": 1,
    "SE": 1,
    "NO": 1,
    "DK": 1,
    "CZ": 1,
    "HU": 1,
    "UA": 2,
    "RO": 2,
    "GR": 2,
    "FI": 2,
    "ZA": 2,
    "EG": 2,
    "IL": 2,
    "TR": 3,
    "RU": 3,
    "SA": 3,
    "KE": 3,
    "NG": 1,
    "AE": 4,
    "PK": 5,
    "IN": 5,
    "BD": 6,
    "TH": 7,
    "VN": 7,
    "ID": 7,
    "CN": 8,
    "SG": 8,
    "MY": 8,
    "PH": 8,
    "TW": 8,
    "HK": 8,
    "KR": 9,
    "JP": 9,
    "AU": 10,
    "NZ": 12,
}


def extract_country_iso2(account: Mapping[str, Any]) -> str | None:
    """Extract normalized ISO-2 country code from an account's profile metadata."""
    meta = account.get("profile_metadata") or {}
    if not isinstance(meta, Mapping):
        return None
    iso2 = normalize_country_code(raw_country=meta.get("country"), location=meta.get("location"))
    return iso2 if iso2 in ISO2_TO_COUNTRY else None


def compute_country_hotspots(
    accounts: Sequence[Mapping[str, Any]],
    suspicious_cutoff: float,
    high_risk_cutoff: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Rank countries by overrepresentation (lift vs. overall bot rate) and compute coverage."""
    by_iso2: dict[str, list[float]] = defaultdict(list)
    susp_total = 0
    susp_with_country = 0
    without_country = 0

    for acc in accounts:
        score = float(acc.get("bot_score") or 0.0)
        is_susp = score >= suspicious_cutoff
        susp_total += int(is_susp)
        iso2 = extract_country_iso2(acc)
        if iso2:
            by_iso2[iso2].append(score)
            susp_with_country += int(is_susp)
        else:
            without_country += 1

    total = len(accounts)
    overall_rate = (susp_total / total) if total else 0.0
    hotspots = [
        _build_country_hotspot_row(iso2, scores, suspicious_cutoff, high_risk_cutoff, overall_rate)
        for iso2, scores in by_iso2.items()
    ]
    hotspots.sort(key=lambda r: (not r["is_overrepresented"], -r["lift"], -r["suspicious"], -r["accounts"]))

    with_country = total - without_country
    coverage = {
        "total": total,
        "with_country": with_country,
        "without_country": without_country,
        "coverage_pct": round(with_country / total * 100.0, 1) if total else 0.0,
        "countries_count": len(by_iso2),
        "suspicious_total": susp_total,
        "suspicious_with_country": susp_with_country,
        "suspicious_coverage_pct": round(susp_with_country / susp_total * 100.0, 1) if susp_total else 0.0,
    }
    return hotspots, coverage


def _build_country_hotspot_row(
    iso2: str,
    scores: Sequence[float],
    suspicious_cutoff: float,
    high_risk_cutoff: float,
    overall_rate: float,
) -> dict[str, Any]:
    _, de_name = ISO2_TO_COUNTRY[iso2]
    cnt = len(scores)
    susp = sum(1 for s in scores if s >= suspicious_cutoff)
    high = sum(1 for s in scores if s >= high_risk_cutoff)
    rate = (susp / cnt) if cnt else 0.0
    lift = round(rate / overall_rate, 2) if overall_rate > 0 else 0.0
    return {
        "iso2": iso2,
        "country": de_name,
        "accounts": cnt,
        "suspicious": susp,
        "high_risk": high,
        "bot_rate_pct": round(rate * 100.0, 1),
        "avg_score": round(sum(scores) / cnt, 1) if cnt else 0.0,
        "lift": lift,
        "is_overrepresented": cnt >= 3 and susp >= 2 and lift >= 1.35,
    }


def _corridor_from_quiet_center(center_utc: float) -> tuple[str, int]:
    """Map the center hour (UTC) of a 6h sleep window to a plausible region corridor and UTC offset."""
    raw_offset = round(3.5 - center_utc)
    while raw_offset < -11:
        raw_offset += 24
    while raw_offset > 12:
        raw_offset -= 24

    if -1 <= raw_offset <= 3:
        return "Europa / Afrika / Naher Osten (ca. UTC+0 bis UTC+3)", raw_offset
    if 4 <= raw_offset <= 6:
        return "Osteuropa / West- & Zentralasien (ca. UTC+4 bis UTC+6)", raw_offset
    if 7 <= raw_offset <= 10:
        return "Südost- & Ostasien / Australien (ca. UTC+7 bis UTC+10)", raw_offset
    if -8 <= raw_offset <= -3:
        return "Nord- & Südamerika (ca. UTC-8 bis UTC-3)", raw_offset
    return f"Rand-Zeitzone / Versetzter Schichtbetrieb (ca. UTC{raw_offset:+d})", raw_offset


def _find_quiet_6h_window(hourly_counts: Sequence[int], total: int) -> tuple[int, int, float]:
    """Find the circular 6-hour UTC window with the fewest posts."""
    best_start = 0
    best_sum = total + 1
    for start in range(24):
        window_sum = sum(hourly_counts[(start + offset) % 24] for offset in range(6))
        if window_sum < best_sum:
            best_sum = window_sum
            best_start = start
    quiet_end = (best_start + 6) % 24
    quiet_share_pct = round(best_sum / total * 100.0, 1) if total else 0.0
    return best_start, quiet_end, quiet_share_pct


def _detect_geo_time_discrepancies(
    inferred_offset: int | None,
    hotspots: Sequence[Mapping[str, Any]],
    susp_total: int,
    quiet_window: tuple[int, int],
) -> list[str]:
    if inferred_offset is None or not hotspots or susp_total < 15:
        return []
    top_geo = hotspots[0]
    expected = _COUNTRY_APPROX_UTC_OFFSET.get(str(top_geo["iso2"]))
    if expected is None or int(top_geo["suspicious"]) < 3:
        return []
    diff = abs(expected - inferred_offset)
    if min(diff, 24 - diff) < 5:
        return []
    q_start, q_end = quiet_window
    return [
        f"Geo-Zeit-Diskrepanz: Häufigstes Profil-Land ist {top_geo['country']} (ca. UTC{expected:+d}), "
        f"das UTC-Ruhefenster ({q_start:02d}:00–{q_end:02d}:00 UTC) passt jedoch eher zu UTC{inferred_offset:+d} "
        "(Indiz für VPN, verschleierte Profilangaben oder versetzte Automatisierung)."
    ]


def compute_timezone_profile(
    posts: Sequence[Mapping[str, Any]],
    suspicious_ids: set[str],
    hotspots: Sequence[Mapping[str, Any]],
    no_sleep_account_count: int,
) -> dict[str, Any]:
    """Compare 24h UTC posting rhythms of suspicious vs. baseline accounts and infer a corridor."""
    susp_hours = [0] * 24
    base_hours = [0] * 24

    for post in posts:
        dt = parse_iso_datetime(post.get("published_at"))
        if dt is None:
            continue
        target = susp_hours if str(post.get("account_id") or "") in suspicious_ids else base_hours
        target[dt.hour] += 1

    susp_total = sum(susp_hours)
    peak_hours = sorted(range(24), key=lambda h: (-susp_hours[h], h))[:3] if susp_total else []
    q_start, q_end, quiet_share_pct = _find_quiet_6h_window(susp_hours, susp_total)
    is_24_7 = (susp_total >= 24 and quiet_share_pct >= 14.0) or (
        len(suspicious_ids) >= 4 and no_sleep_account_count / max(1, len(suspicious_ids)) >= 0.30
    )

    inferred_offset: int | None = None
    if susp_total < 10:
        corridor = "Zu wenige Zeitstempel (< 10 auffällige Posts) für Zeitzonen-Ableitung"
    elif is_24_7:
        corridor = "24/7-Aktivität ohne klare Schlafphase (Hinweis auf Vollautomatisierung / Schichtbetrieb)"
    else:
        corridor, inferred_offset = _corridor_from_quiet_center((q_start + 3.0) % 24.0)

    return {
        "suspicious_hourly_utc": susp_hours,
        "baseline_hourly_utc": base_hours,
        "suspicious_post_count": susp_total,
        "baseline_post_count": sum(base_hours),
        "peak_hours_utc": peak_hours,
        "quiet_window_utc": (q_start, q_end),
        "quiet_share_pct": quiet_share_pct,
        "is_24_7_pattern": is_24_7,
        "plausible_corridor": corridor,
        "inferred_utc_offset": inferred_offset,
        "geo_time_discrepancies": _detect_geo_time_discrepancies(
            inferred_offset, hotspots, susp_total, (q_start, q_end)
        ),
    }


def compute_language_signals(
    posts: Sequence[Mapping[str, Any]],
    suspicious_ids: set[str],
    signal_map: Mapping[str, set[str]],
) -> dict[str, Any]:
    """Compare language distributions of suspicious vs. baseline posts and count Unicode obfuscation."""
    susp_langs: Counter[str] = Counter()
    base_langs: Counter[str] = Counter()

    for post in posts:
        lang = str(post.get("lang") or "").strip().lower()
        if not lang or lang in ("und", "unknown", "none"):
            continue
        bucket = susp_langs if str(post.get("account_id") or "") in suspicious_ids else base_langs
        bucket[lang] += 1

    susp_total = sum(susp_langs.values())
    base_total = sum(base_langs.values())
    dom_base = base_langs.most_common(1)[0][0] if base_langs else None
    foreign_cnt = sum(c for lg, c in susp_langs.items() if lg != dom_base) if dom_base else 0
    obf_cnt = sum(1 for aid in suspicious_ids if "unicode_obfuscation" in signal_map.get(aid, set()))

    return {
        "baseline_top_langs": [(lg, c, round(c / base_total * 100.0, 1)) for lg, c in base_langs.most_common(5)],
        "suspicious_top_langs": [(lg, c, round(c / susp_total * 100.0, 1)) for lg, c in susp_langs.most_common(5)],
        "dominant_baseline_lang": dom_base,
        "foreign_language_share_pct": round(foreign_cnt / susp_total * 100.0, 1) if (susp_total and dom_base) else 0.0,
        "unicode_obfuscation_accounts": obf_cnt,
    }


def compute_creation_cohorts(
    accounts: Sequence[Mapping[str, Any]],
    suspicious_cutoff: float,
) -> dict[str, Any]:
    """Group accounts by creation month (YYYY-MM) and detect batch-registration bursts."""
    susp_months: Counter[str] = Counter()
    base_months: Counter[str] = Counter()

    for acc in accounts:
        dt = parse_iso_datetime(acc.get("account_created_at"))
        if dt is None:
            continue
        bucket = susp_months if float(acc.get("bot_score") or 0.0) >= suspicious_cutoff else base_months
        bucket[dt.strftime("%Y-%m")] += 1

    all_months = sorted(set(susp_months) | set(base_months))[-18:]
    rows = [{"month": ym, "suspicious": susp_months[ym], "baseline": base_months[ym]} for ym in all_months]
    total_susp_dated = sum(susp_months.values())
    peak_month, peak_cnt = susp_months.most_common(1)[0] if susp_months else (None, 0)
    has_burst = bool(
        peak_month and peak_cnt >= 3 and total_susp_dated >= 5 and (peak_cnt / total_susp_dated) >= 0.35
    )
    return {
        "rows": rows,
        "total_suspicious_with_created_at": total_susp_dated,
        "peak_month": peak_month,
        "peak_count": peak_cnt,
        "has_creation_burst": has_burst,
    }


def _profile_single_campaign_geo(
    camp: Mapping[str, Any],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
) -> tuple[str, dict[str, Any]]:
    member_ids = [str(aid) for aid in (camp.get("account_ids") or [])]
    country_counter: Counter[str] = Counter()
    for aid in member_ids:
        acc = accounts_by_id.get(aid)
        iso2 = extract_country_iso2(acc) if acc else None
        if iso2:
            country_counter[iso2] += 1

    if not country_counter:
        bucket, pattern = "unknown", "Ohne Länderangabe"
    elif len(country_counter) == 1:
        bucket, pattern = "single", "Konzentriert (1 Land)"
    else:
        bucket, pattern = "multi", f"International verteilt ({len(country_counter)} Länder)"

    ctx = str(camp.get("target_context") or "")
    label = (
        f"Zielübergreifend ({str(camp.get('platform') or '').upper()})"
        if ctx.startswith("cross_target:")
        else strip_trailing_video_id(context_labels.get(ctx, ctx))
    )
    top_countries = [f"{ISO2_TO_COUNTRY[iso][1]} ({cnt})" for iso, cnt in country_counter.most_common(3)]
    return bucket, {
        "campaign_id": str(camp.get("campaign_id") or ""),
        "label": label,
        "platform": str(camp.get("platform") or ""),
        "account_count": int(camp.get("account_count") or len(member_ids)),
        "avg_bot_score": round(float(camp.get("avg_bot_score") or 0.0), 1),
        "geo_pattern": pattern,
        "top_countries": ", ".join(top_countries) if top_countries else "Keine Angabe",
    }


def compute_campaign_geo_profiles(
    campaigns: Sequence[Mapping[str, Any]],
    accounts_by_id: Mapping[str, Mapping[str, Any]],
    context_labels: Mapping[str, str],
) -> dict[str, Any]:
    """Classify each detected campaign as single-country, multi-country, or unknown origin."""
    counts = {"single": 0, "multi": 0, "unknown": 0}
    details: list[dict[str, Any]] = []
    for camp in campaigns:
        bucket, detail = _profile_single_campaign_geo(camp, accounts_by_id, context_labels)
        counts[bucket] += 1
        details.append(detail)
    return {
        "single_country_campaigns": counts["single"],
        "multi_country_campaigns": counts["multi"],
        "unknown_geo_campaigns": counts["unknown"],
        "details": details[:6],
    }


def build_origin_summary(
    hotspots: Sequence[Mapping[str, Any]],
    geo_coverage: Mapping[str, Any],
    tz_profile: Mapping[str, Any],
    lang_signals: Mapping[str, Any],
) -> tuple[str, str]:
    """Synthesize a concise German origin hypothesis plus an OSINT confidence rating."""
    cov_pct = float(geo_coverage["coverage_pct"])
    susp_posts = int(tz_profile["suspicious_post_count"])
    if cov_pct >= 50.0 and susp_posts >= 20:
        confidence = "Hoch"
    elif cov_pct >= 20.0 or susp_posts >= 15:
        confidence = "Mittel"
    else:
        confidence = "Gering"

    parts: list[str] = []
    overrep = [h for h in hotspots if h["is_overrepresented"]]
    if overrep:
        top = overrep[0]
        parts.append(
            f"Statistisch am stärksten überrepräsentiert bei den Profil-Ländern ist **{top['country']} ({top['iso2']})** "
            f"mit {top['bot_rate_pct']:.1f} % Bot-Anteil ({top['lift']:.1f}× Baseline, n={top['accounts']})."
        )
    elif hotspots:
        top = hotspots[0]
        parts.append(
            f"Häufigstes angegebenes Herkunftsland ist **{top['country']} ({top['iso2']})** "
            f"({top['suspicious']} auffällige von {top['accounts']} Accounts)."
        )
    else:
        parts.append(
            "Keine öffentlichen Profil-Länderangaben im aktuellen Ausschnitt vorhanden "
            "(z. B. reine Reddit-Daten oder Accounts ohne Länderfeld)."
        )

    parts.append(f"Zeitprofil: **{tz_profile['plausible_corridor']}**.")
    if float(lang_signals["foreign_language_share_pct"]) >= 25.0 and lang_signals["dominant_baseline_lang"]:
        parts.append(
            f"Auffällig: {lang_signals['foreign_language_share_pct']:.1f} % der verdächtigen Posts weichen von der "
            f"Hauptsprache der Diskussion (`{lang_signals['dominant_baseline_lang']}`) ab."
        )
    return " ".join(parts), confidence
