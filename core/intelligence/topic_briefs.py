"""Domain-authentic OSINT topic briefs, typical disinformation vectors, and argumentation axes.

Provides neutral, up-to-date German contextual briefings (late 2026) and deterministic,
word-boundary argumentation-axis classifiers for every canonical conflict and political
discourse category — zero external dependencies and 100% PII-free.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from core.text_signals import normalize_conflict_topic


@dataclass(frozen=True)
class ArgumentAxisSpec:
    """One concrete substantive line of argumentation observed inside a conflict or topic."""

    key: str
    label: str
    description: str
    color: str
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class TopicBriefSpec:
    """Neutral editorial dossier context and substantive argumentation axes for one topic."""

    topic: str
    subtitle: str
    overview: str
    disinfo_vectors: tuple[str, ...]
    axes: tuple[ArgumentAxisSpec, ...]


def _rx(terms: Sequence[str], *, prefix: Sequence[str] = ()) -> re.Pattern[str]:
    """Compile a case-insensitive Unicode regex for exact terms and safe word-start prefixes."""
    parts: list[str] = []
    if terms:
        exact_alt = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        parts.append(rf"(?<!\w)(?:{exact_alt})(?!\w)")
    if prefix:
        pref_alt = "|".join(re.escape(p) for p in sorted(prefix, key=len, reverse=True))
        parts.append(rf"(?<!\w)(?:{pref_alt})")
    return re.compile("|".join(parts), re.IGNORECASE | re.UNICODE)


_TOPIC_BRIEFS: dict[str, TopicBriefSpec] = {
    "Ukraine / Russland": TopicBriefSpec(
        topic="Ukraine / Russland",
        subtitle="Europäischer Angriffskrieg · NATO-Ostflanke · Infrastruktur- & Drohnenkrieg",
        overview=(
            "Im Fokus stehen der russische Angriffskrieg gegen die Ukraine, Luft- und Drohnenschläge auf "
            "Städte und Energie-Infrastruktur, Debatten über westliche Waffensysteme sowie Sanktions- und "
            "Verhandlungsfragen im transatlantischen Bündnis."
        ),
        disinfo_vectors=(
            "Eskalations- und Atomkriegs-Warnungen rund um westliche Waffensysteme (z. B. Taurus, NATO-Rolle)",
            "Kosten- und Sanktions-Framing zur Schwächung öffentlicher Unterstützung (Energiepreise, Steuergelder)",
            "Koordinierte Schuldumkehr, scheinbare Friedensappelle ohne Sicherheitsgarantien und Copy-Paste-Kommentare",
        ),
        axes=(
            ArgumentAxisSpec(
                key="weapons_escalation",
                label="Waffenlieferungen & Eskalationswarnung",
                description="Debatte über Waffensysteme, NATO-Beteiligung und Eskalationsrisiken.",
                color="#EF4444",
                pattern=_rx(
                    ("taurus", "eskalation", "atomkrieg", "nuclear", "ww3", "weltkrieg", "stellvertreterkrieg",
                     "proxy war", "kriegstreiber", "warmonger", "nato-eintritt", "langstreckenwaffen"),
                    prefix=("waffenliefer", "eskalat", "atomwaff", "marschflugkörper"),
                ),
            ),
            ArgumentAxisSpec(
                key="defense_sovereignty",
                label="Verteidigung & Souveränität",
                description="Unterstützung ukrainischer Selbstverteidigung, Abschreckung und Völkerrecht.",
                color="#38BDF8",
                pattern=_rx(
                    ("aggressor", "angriffskrieg", "selbstverteidigung", "souveränität", "sovereignty",
                     "kriegsverbrechen", "war crimes", "luftabwehr", "air defense", "unterstützung", "standwithukraine"),
                    prefix=("verteidig", "abschreck"),
                ),
            ),
            ArgumentAxisSpec(
                key="peace_negotiations",
                label="Verhandlungs- & Friedensappell",
                description="Forderungen nach Waffenstillstand, Diplomatie oder Konflikt-Einfrierung.",
                color="#14B8A6",
                pattern=_rx(
                    ("frieden", "peace", "waffenstillstand", "ceasefire", "diplomatie", "diplomacy",
                     "verhandeln", "negotiate", "kompromiss", "einfrieren"),
                    prefix=("verhandlung", "friedens"),
                ),
            ),
            ArgumentAxisSpec(
                key="sanctions_costs",
                label="Sanktions- & Kostenkritik",
                description="Fokus auf wirtschaftliche Folgen, Energiepreise, Milliardenhilfen und Steuergelder.",
                color="#F59E0B",
                pattern=_rx(
                    ("steuergelder", "milliarden", "billions", "energiepreise", "gaspreis", "inflation",
                     "wirtschaftsschaden", "zahlmeister", "eigenes land"),
                    prefix=("sanktion", "steuerzahl"),
                ),
            ),
        ),
    ),
    "Nahost / Israel-Gaza": TopicBriefSpec(
        topic="Nahost / Israel-Gaza",
        subtitle="Israel · Gaza · Westjordanland · Libanon & regionale Stellvertreter",
        overview=(
            "Zentrale Konfliktlinien betreffen Militäroperationen in Gaza und im Westjordanland, die humanitäre "
            "Versorgungslage, Geisel- und Waffenruhe-Verhandlungen sowie Auseinandersetzungen mit Hisbollah "
            "und regionalen Milizen im Libanon und in Syrien."
        ),
        disinfo_vectors=(
            "Stark emotionalisierte Zuspitzungen und kontextlose Bild-/Video-Behauptungen aus Kampfgebieten",
            "Koordinierte Kampagnen-Hashtags und identische Parolen unter deutschen und internationalen News-Kanälen",
            "Delegitimierung journalistischer Berichterstattung durch pauschale Einseitigkeits- oder Zensurvorwürfe",
        ),
        axes=(
            ArgumentAxisSpec(
                key="humanitarian_ceasefire",
                label="Humanitäre Lage & Waffenruhe",
                description="Fokus auf Zivilbevölkerung, Hilfslieferungen, Völkerrecht und Waffenruhe.",
                color="#38BDF8",
                pattern=_rx(
                    ("zivilisten", "civilians", "waffenruhe", "ceasefire", "hunger", "famine", "hilfslieferungen",
                     "humanitär", "humanitarian", "genozid", "genocide", "völkerrecht", "international law", "freepalestine"),
                    prefix=("völkerrecht", "kriegsverbrech", "menschenrecht"),
                ),
            ),
            ArgumentAxisSpec(
                key="self_defense_terror",
                label="Selbstverteidigung & Terrorabwehr",
                description="Fokus auf Geiselbefreiung, Hamas-Bedrohung und israelisches Sicherheitsrecht.",
                color="#F59E0B",
                pattern=_rx(
                    ("geiseln", "hostages", "terror", "terroristen", "terrorists", "selbstverteidigung",
                     "self-defense", "existenzrecht", "oktober", "october 7", "raketen", "istandwithisrael"),
                    prefix=("terror", "hamas"),
                ),
            ),
            ArgumentAxisSpec(
                key="regional_front",
                label="Regionale Ausweitung (Libanon / Westbank)",
                description="Eskalation im Libanon, mit Hisbollah, in Syrien und im Westjordanland.",
                color="#EF4444",
                pattern=_rx(
                    ("hisbollah", "hezbollah", "libanon", "lebanon", "beirut", "westbank", "westjordanland",
                     "siedler", "settlers", "syrien", "syria", "grenze"),
                    prefix=("siedlung", "eskalat"),
                ),
            ),
            ArgumentAxisSpec(
                key="media_bias",
                label="Medien- & Doppelmoral-Kritik",
                description="Vorwürfe einseitiger Berichterstattung, Propaganda oder politischer Doppelmoral.",
                color="#A78BFA",
                pattern=_rx(
                    ("doppelmoral", "double standard", "propaganda", "einseitig", "zensur", "censorship",
                     "lügen", "lies", "mainstream", "verschweigen", "heuchelei", "hypocrisy"),
                    prefix=("medien", "lügenpress"),
                ),
            ),
        ),
    ),
    "Iran / Persischer Golf": TopicBriefSpec(
        topic="Iran / Persischer Golf",
        subtitle="US-Israel-Iran-Konflikt 2026 · Straße von Hormus · Energie- & Stellvertreterkrieg",
        overview=(
            "Im Mittelpunkt stehen die militärische Konfrontation zwischen den USA, Israel und dem Iran, "
            "Störungen und Blockaden in der Straße von Hormus mit globalen Energiepreis-Folgen, "
            "Raketen-/Drohnenangriffe sowie die Rolle von Revolutionsgarde und Huthi-Milizen."
        ),
        disinfo_vectors=(
            "Panik-Narrative rund um Treibstoff-, Ölpreis- und Versorgungsengpässe (Straße von Hormus)",
            "Überhöhte oder nicht verifizierte Militär- und Schadensmeldungen auf beiden Konfliktseiten",
            "Staatlich verstärkte Propaganda-Frames zu Vergeltung, Atomprogramm und regionalen Verbündeten",
        ),
        axes=(
            ArgumentAxisSpec(
                key="military_retaliation",
                label="Militärschlag & Vergeltungsspirale",
                description="Luftschläge, Raketen- und Drohnenangriffe sowie gegenseitige Vergeltungsdrohungen.",
                color="#EF4444",
                pattern=_rx(
                    ("luftschlag", "luftschläge", "airstrike", "airstrikes", "raketen", "missiles", "drohnen",
                     "drones", "vergeltung", "retaliation", "irgc", "revolutionsgarde", "huthi", "houthi", "houthis"),
                    prefix=("militär", "angriff", "eskalat"),
                ),
            ),
            ArgumentAxisSpec(
                key="hormuz_energy",
                label="Straße von Hormus & Öl-/Energiekrise",
                description="Seehandels-Blockade, Öl- und Spritpreise sowie globale Inflationsfolgen.",
                color="#F59E0B",
                pattern=_rx(
                    ("hormus", "hormuz", "tanker", "ölpreis", "oil price", "benzin", "diesel", "sprit",
                     "fuel", "blockade", "inflation", "energiekrise", "schifffahrt", "shipping"),
                    prefix=("energie", "ölblock", "treibstoff"),
                ),
            ),
            ArgumentAxisSpec(
                key="nuclear_deterrence",
                label="Atomprogramm & Abschreckung",
                description="Uran-Anreicherung, IAEA-Kontrollen und nukleare Bedrohungsszenarien.",
                color="#A78BFA",
                pattern=_rx(
                    ("atomwaffe", "atomwaffen", "nuclear", "uran", "uranium", "iaea", "natanz", "fordow",
                     "atomabkommen", "atombombe", "anreicherung", "enrichment"),
                    prefix=("atom", "nuklear"),
                ),
            ),
            ArgumentAxisSpec(
                key="regime_opposition",
                label="Regimekritik & Innenlage Iran",
                description="Debatten über die Führung in Teheran, Proteste, Unterdrückung und Regimewechsel.",
                color="#38BDF8",
                pattern=_rx(
                    ("mullah", "mullahs", "regime", "proteste", "protests", "opposition", "freiheit",
                     "freedom", "diktatur", "khamenei", "chamenei", "unterdrückung"),
                    prefix=("regime", "menschenrecht"),
                ),
            ),
        ),
    ),
    "USA / Kuba & Venezuela": TopicBriefSpec(
        topic="USA / Kuba & Venezuela",
        subtitle="US-Luftschläge auf Havanna (Dez. 2026) · Ölblockade · Venezuela & Karibik",
        overview=(
            "Nach der US-Intervention in Venezuela (Januar 2026) und der monatelangen Ölblockade gegen Kuba "
            "eskaliert der Konflikt mit den gezielten US-Luftschlägen auf Militäranlagen und eine Marinewerft "
            "in Havanna am 28. Dezember 2026 — begleitet von scharfen Debatten über Völkerrecht und Regimewechsel."
        ),
        disinfo_vectors=(
            "Scharfe Lager-Polarisierung zwischen ‚eklatantem Völkerrechtsbruch‘ und ‚Befreiung / Drohnen-Abwehr‘",
            "Unverifizierte Explosions-, Satelliten- oder Drohnenbilder aus Havanna und der Karibik",
            "Koordinierte Verknüpfung mit Iran- und Venezuela-Narrativen zur Zuspitzung eines globalen US-Kriegs-Frames",
        ),
        axes=(
            ArgumentAxisSpec(
                key="sovereignty_intlaw",
                label="Völkerrecht & Souveränitäts-Kritik",
                description="Bewertung der US-Schläge als Völkerrechtsbruch, Aggression oder Imperialismus.",
                color="#EF4444",
                pattern=_rx(
                    ("völkerrechtsbruch", "völkerrechtswidrig", "völkerrecht", "international law", "aggression",
                     "souveränität", "sovereignty", "hinterhof", "backyard", "imperialismus", "imperialism",
                     "un-charta", "verurteilt", "condemned", "unjustified"),
                    prefix=("völkerrecht", "imperialis"),
                ),
            ),
            ArgumentAxisSpec(
                key="drones_regime_change",
                label="Drohnen-Bedrohung & Regimewechsel",
                description="US-Begründung über offensive Drohnen/Raketen sowie Forderungen nach politischem Wandel.",
                color="#38BDF8",
                pattern=_rx(
                    ("drohnen", "drones", "raketen", "missiles", "befreien", "befreiung", "liberate",
                     "diktatur", "dictatorship", "regime", "nationale sicherheit", "national security",
                     "präzisionsschlag", "precision strike", "shipyard", "werft", "communist", "kommunistisch"),
                    prefix=("drohnen", "präzisions", "befrei"),
                ),
            ),
            ArgumentAxisSpec(
                key="blockade_crisis",
                label="Ölblockade & Versorgungskrise",
                description="Folgen der Treibstoffblockade, Stromausfälle, Embargo und wirtschaftliche Not auf Kuba.",
                color="#F59E0B",
                pattern=_rx(
                    ("ölblockade", "oil blockade", "fuel blockade", "embargo", "stromausfall", "power cuts",
                     "diesel", "tanker", "sanktionen", "sanctions", "versorgung", "humanitär", "blackout"),
                    prefix=("blockad", "stromausf"),
                ),
            ),
            ArgumentAxisSpec(
                key="latam_domino",
                label="Regionaler Domino-Effekt (Venezuela / LatAm)",
                description="Parallelen zur Venezuela-Operation (Maduro), Schweinebucht 1961 und US-Kongresskritik.",
                color="#A78BFA",
                pattern=_rx(
                    ("venezuela", "maduro", "caracas", "schweinebucht", "bay of pigs", "karibik", "caribbean",
                     "lateinamerika", "latin america", "southcom", "guantanamo", "guantánamo", "war powers", "iran"),
                    prefix=("venezuel", "lateinamerik"),
                ),
            ),
        ),
    ),
    "Taiwan / Indopazifik": TopicBriefSpec(
        topic="Taiwan / Indopazifik",
        subtitle="Taiwanstraße · Südchinesisches Meer · Halbleiter-Lieferketten & Großmacht-Rivalität",
        overview=(
            "Im Mittelpunkt stehen militärische Manöver und Abschreckung rund um Taiwan und das Südchinesische Meer, "
            "die strategische Bedeutung der Halbleiter-Produktion (TSMC) sowie die geopolitische Rivalität "
            "zwischen China, den USA, Japan und regionalen Partnern."
        ),
        disinfo_vectors=(
            "Ein-China- und Unvermeidbarkeits-Narrative zur Einschüchterung oder Delegitimierung Taiwans",
            "Überzeichnete Invasions- und Handelskriegs-Prognosen rund um Chip-Lieferketten",
            "Staatlich geprägte Auslandsmedien-Frames kombiniert mit koordinierten Kommentar-Verstärkern",
        ),
        axes=(
            ArgumentAxisSpec(
                key="military_strait",
                label="Militärische Abschreckung & Taiwanstraße",
                description="Manöver, See-/Luftblockaden, Südchinesisches Meer und US-Abschreckung.",
                color="#EF4444",
                pattern=_rx(
                    ("invasion", "blockade", "manöver", "drills", "flotte", "navy", "abschreckung", "deterrence",
                     "südchinesisches meer", "south china sea", "taiwanstraße", "taiwan strait", "senkaku"),
                    prefix=("militär", "inva"),
                ),
            ),
            ArgumentAxisSpec(
                key="chips_supply_chain",
                label="Halbleiter, TSMC & Lieferketten",
                description="Wirtschaftliche Abhängigkeit von Chips, Exportkontrollen und Technologierivalität.",
                color="#F59E0B",
                pattern=_rx(
                    ("tsmc", "chips", "chip", "halbleiter", "semiconductor", "semiconductors", "lieferketten",
                     "supply chain", "zölle", "tariffs", "export", "abhängigkeit", "tech"),
                    prefix=("halbleit", "lieferkett"),
                ),
            ),
            ArgumentAxisSpec(
                key="sovereignty_one_china",
                label="Souveränität vs. Ein-China-Narrativ",
                description="Politischer Status Taiwans, Demokratie-Argumente vs. Pekings Wiedervereinigungsanspruch.",
                color="#38BDF8",
                pattern=_rx(
                    ("unabhängigkeit", "independence", "demokratie", "democracy", "ein-china", "one china",
                     "wiedervereinigung", "reunification", "ccp", "kpch", "separatisten", "souveränität"),
                    prefix=("souverän", "unabhängig"),
                ),
            ),
            ArgumentAxisSpec(
                key="nk_regional_allies",
                label="Nordkorea & Regionale Allianzen",
                description="Raketentests Nordkoreas sowie sicherheitspolitische Rolle Japans und Südkoreas.",
                color="#A78BFA",
                pattern=_rx(
                    ("nordkorea", "north korea", "pyongyang", "pjöngjang", "japan", "südkorea", "south korea",
                     "raketentest", "bündnis", "aukus", "quad"),
                    prefix=("nordkore", "indopazif"),
                ),
            ),
        ),
    ),
    "US-Politik & Transatlantik": TopicBriefSpec(
        topic="US-Politik & Transatlantik",
        subtitle="Nicht-Konflikt · US-Innenpolitik, Handelspolitik, Kongress & transatlantische Beziehungen",
        overview=(
            "Dieser politische Diskursraum bündelt Debatten über die US-Regierung, Handels- und Strafzölle, "
            "transatlantische Spannungen (u. a. NATO-Lastenteilung und Grönland), Kongresskontrolle "
            "über Militäreinsätze sowie die starke innenpolitische Polarisierung in den USA."
        ),
        disinfo_vectors=(
            "Stark personalisierte Polarisierung und Kulturkampf-Parolen ohne sachlichen Bezug zum Ausgangsbeitrag",
            "Koordinierte Kommentar-Wellen zu Strafzöllen, Inflation und angeblichem Bündnisbruch mit Europa",
            "Verstärkung von Institutionen-Misstrauen (Gerichte, Kongress, Medien) über repetitive Schlagworte",
        ),
        axes=(
            ArgumentAxisSpec(
                key="tariffs_trade",
                label="Zölle, Handel & Wirtschaftskrieg",
                description="Auswirkungen von US-Strafzöllen, Handelskriegen und Inflation auf Europa und die USA.",
                color="#F59E0B",
                pattern=_rx(
                    ("zölle", "strafzölle", "tariffs", "handelskrieg", "trade war", "inflation", "wirtschaft",
                     "economy", "export", "import", "rezession", "märkte"),
                    prefix=("zoll", "handelskrieg"),
                ),
            ),
            ArgumentAxisSpec(
                key="foreign_war_powers",
                label="Außenpolitik, Grönland & Kongresskontrolle",
                description="Debatten über US-Alleingänge, War-Powers-Resolutionen, NATO und Grönland.",
                color="#38BDF8",
                pattern=_rx(
                    ("war powers", "kongress", "congress", "senat", "senate", "grönland", "greenland",
                     "nato", "alleingang", "außenpolitik", "foreign policy", "rubio", "hegseth", "pentagon"),
                    prefix=("transatlant", "außenpolit"),
                ),
            ),
            ArgumentAxisSpec(
                key="us_polarization",
                label="US-Innenpolitik & Kulturkampf",
                description="Polarisierung zwischen MAGA/Republikanern und Demokraten, Medien- und Justizkritik.",
                color="#A78BFA",
                pattern=_rx(
                    ("maga", "democrats", "demokraten", "republicans", "republikaner", "deep state",
                     "fake news", "verfassung", "constitution", "midterms", "wahlen", "elections", "truth social"),
                    prefix=("polarisier", "kulturkampf"),
                ),
            ),
        ),
    ),
    "Deutschland & Europa": TopicBriefSpec(
        topic="Deutschland & Europa",
        subtitle="Nicht-Konflikt · Bundespolitik, EU-Debatten, Wirtschaft, Migration & Medienkritik",
        overview=(
            "Umfasst innenpolitische und europäische Debatten rund um Bundestag, Parteien und Koalitionen, "
            "Wirtschafts-, Energie- und Haushaltspolitik (Schuldenbremse), Migrations- und Sicherheitspolitik "
            "sowie wiederkehrende Kritik an öffentlich-rechtlichen Medien."
        ),
        disinfo_vectors=(
            "Pauschale Delegitimierung von Medien und Institutionen (‚Staatsfunk‘, ‚GEZ-Lügen‘, ‚Altparteien‘)",
            "Zuspitzung von Migrations-, Energie- und Wirtschaftsthemen mit emotionalen Appellen und Suggestivfragen",
            "Themenfremdes Hijacking unter beliebigen Nachrichtenvideos zur Verbreitung parteipolitischer Parolen",
        ),
        axes=(
            ArgumentAxisSpec(
                key="migration_security",
                label="Migration & Innere Sicherheit",
                description="Debatten über Asylpolitik, Grenzkontrollen, Abschiebungen und innere Sicherheit.",
                color="#EF4444",
                pattern=_rx(
                    ("migration", "asyl", "asylpolitik", "grenzen", "abschiebung", "abschiebungen", "sicherheit",
                     "kriminalität", "integration", "flüchtlinge", "remigration"),
                    prefix=("migrat", "asyl", "abschieb"),
                ),
            ),
            ArgumentAxisSpec(
                key="economy_energy",
                label="Wirtschaft, Energie & Haushalt",
                description="Schuldenbremse, Energiepreise, Industriestandort, Steuern und Sozialstaat.",
                color="#F59E0B",
                pattern=_rx(
                    ("schuldenbremse", "wirtschaft", "energie", "strompreis", "steuern", "industrie",
                     "rezession", "haushalt", "bürgergeld", "rente", "inflation", "deindustrialisierung"),
                    prefix=("wirtschaft", "energie", "steuer"),
                ),
            ),
            ArgumentAxisSpec(
                key="party_coalition",
                label="Parteienstreit & Regierungsbildung",
                description="Auseinandersetzungen um Bundestag, Koalitionen, Wahlprogramme und EU-Kurs.",
                color="#38BDF8",
                pattern=_rx(
                    ("bundestag", "bundesregierung", "merz", "scholz", "habeck", "weidel", "wagenknecht",
                     "afd", "cdu", "csu", "spd", "grüne", "fdp", "bsw", "linke", "koalition", "brüssel", "eu"),
                    prefix=("wahl", "koalit", "partei"),
                ),
            ),
            ArgumentAxisSpec(
                key="media_oerr",
                label="Medien- & ÖRR-Kritik",
                description="Kritik an Rundfunkbeitrag, öffentlich-rechtlichen Sendern und Berichterstattung.",
                color="#A78BFA",
                pattern=_rx(
                    ("gez", "rundfunkbeitrag", "örr", "öffentlich-rechtlich", "staatsfunk", "propaganda",
                     "zensur", "lügenpresse", "framing", "mainstream", "zwangsgebühren"),
                    prefix=("rundfunk", "medien"),
                ),
            ),
        ),
    ),
}

_FALLBACK_BRIEF = TopicBriefSpec(
    topic="Sonstiges",
    subtitle="Nicht-Konflikt · Allgemeine Nachrichten, Gesellschaft & sonstige Themen",
    overview=(
        "Sammelt Beiträge, Videos und Threads außerhalb der fünf geopolitischen Konfliktfelder und der "
        "beiden politischen Schwerpunkte — etwa allgemeine Nachrichten, Gesellschafts-, Technik- oder "
        "kommerzielle Spam-Kommentare unter Nachrichtenvideos."
    ),
    disinfo_vectors=(
        "Themenfremde Spam- und Krypto-Köder-Kommentare unter reichweitenstarken Nachrichtenkanälen",
        "Pauschale Medien- und Institutionskritik ohne konkreten Bezug zum diskutierten Beitrag",
        "Koordinierte Engagement- oder Clickbait-Muster über mehrere Videos hinweg",
    ),
    axes=(
        ArgumentAxisSpec(
            key="general_media_distrust",
            label="Medien- & Vertrauenskritik",
            description="Zweifel an Quellen, Berichterstattung oder Institutionen.",
            color="#F59E0B",
            pattern=_rx(("propaganda", "zensur", "lügen", "fake news", "mainstream", "manipuliert", "staatsfunk")),
        ),
        ArgumentAxisSpec(
            key="general_scam_promo",
            label="Finanz-Köder & Spam-Werbung",
            description="Kommerzielle Krypto-, Trading-, WhatsApp- oder Telegram-Köder.",
            color="#A78BFA",
            pattern=_rx(("bitcoin", "btc", "eth", "crypto", "krypto", "airdrop", "wallet", "whatsapp", "telegram", "forex", "payout")),
        ),
        ArgumentAxisSpec(
            key="general_polarization",
            label="Empörung & Polarisierung",
            description="Stark abwertende oder konfrontative Wortwahl ohne Sachbezug.",
            color="#EF4444",
            pattern=_rx(("skandal", "verrat", "katastrophe", "korrupt", "wahnsinn", "schande", "aufwachen", "wakeup")),
        ),
    ),
)


def get_topic_brief(topic: str | None) -> dict[str, Any]:
    """Return a serializable neutral German context brief for a canonical or legacy topic."""
    norm = normalize_conflict_topic(topic)
    spec = _TOPIC_BRIEFS.get(norm, _FALLBACK_BRIEF)
    return {
        "topic": spec.topic,
        "subtitle": spec.subtitle,
        "overview": spec.overview,
        "disinfo_vectors": list(spec.disinfo_vectors),
    }


def compute_topic_argument_profile(
    topic: str | None,
    susp_blobs: Sequence[str],
    base_blobs: Sequence[str],
) -> list[dict[str, Any]]:
    """Measure topic-specific substantive argumentation axes for suspicious vs. baseline blobs."""
    from collections import Counter

    norm = normalize_conflict_topic(topic)
    spec = _TOPIC_BRIEFS.get(norm, _FALLBACK_BRIEF)
    susp_tot = len(susp_blobs)
    base_tot = len(base_blobs)
    if susp_tot == 0 and base_tot == 0:
        return []

    susp_unique = Counter(b for b in susp_blobs if b)
    base_unique = Counter(b for b in base_blobs if b)

    rows: list[dict[str, Any]] = []
    for axis in spec.axes:
        pat = axis.pattern
        s_cnt = sum(freq for blob, freq in susp_unique.items() if pat.search(blob))
        b_cnt = sum(freq for blob, freq in base_unique.items() if pat.search(blob))
        s_pct = round((s_cnt / susp_tot) * 100.0, 1) if susp_tot > 0 else 0.0
        b_pct = round((b_cnt / base_tot) * 100.0, 1) if base_tot > 0 else 0.0
        rows.append(
            {
                "key": axis.key,
                "label": axis.label,
                "description": axis.description,
                "color": axis.color,
                "suspicious_pct": s_pct,
                "baseline_pct": b_pct,
                "delta_pp": round(s_pct - b_pct, 1),
                "suspicious_count": s_cnt,
                "baseline_count": b_cnt,
            }
        )
    rows.sort(
        key=lambda r: (
            int(r["suspicious_count"]) == 0 and int(r["baseline_count"]) == 0,
            -float(r["suspicious_pct"]),
            -float(r["delta_pp"]),
            -int(r["baseline_count"]),
        )
    )
    return rows


def extract_post_metadata_blob(post: Mapping[str, Any]) -> str:
    """Build a strictly PII-free public-metadata text representation for one post.

    Uses only public news/thread titles, public hashtags, and stored NLP topic keywords
    so substantive topic analysis still works in Public Privacy Mode when raw comment
    texts are omitted from RAM.
    """
    parts: list[str] = []
    meta = post.get("raw_metadata")
    if isinstance(meta, Mapping):
        for key in ("video_title", "post_title", "subreddit"):
            val = str(meta.get(key) or "").strip()
            if val:
                parts.append(val)
    tags = [f"#{str(t).lstrip('#')}" for t in (post.get("hashtags") or ()) if str(t).strip()]
    if tags:
        parts.append(" ".join(tags))
    nlp = post.get("nlp_metrics")
    if isinstance(nlp, Mapping):
        kws = [
            str(k).strip()
            for k in (nlp.get("narrative_keywords") or nlp.get("cluster_keywords") or ())
            if str(k).strip()
        ]
        if kws:
            parts.append(" ".join(kws))
    return " ".join(parts)
