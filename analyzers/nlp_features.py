"""Local NLP feature extraction using sentence-transformers and DBSCAN clustering.

Computes semantic hashtag-to-text similarity, hashtag heterogeneity, and
cross-account duplicate/Spintax text clusters locally without storing raw
embedding vectors in Neon.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Mapping, Optional, Sequence

import numpy as np
from sklearn.cluster import DBSCAN

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

DEFAULT_MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_HASHTAG_RE = re.compile(r"#\w+", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ])")


def _strip_urls(text: str) -> str:
    """Remove URLs and collapse whitespace for text-clustering embeddings."""
    cleaned = _URL_RE.sub(" ", text or "")
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def _strip_hashtags_and_urls(text: str) -> str:
    """Remove URLs and #hashtags so text-vs-hashtag similarity is truly semantic."""
    cleaned = _URL_RE.sub(" ", text or "")
    cleaned = _HASHTAG_RE.sub(" ", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def _humanize_hashtag(tag: str) -> str:
    """Turn a hashtag token like 'CryptoNews' into a readable phrase for embedding."""
    clean = tag.strip().lstrip("#").replace("_", " ")
    return _CAMEL_SPLIT_RE.sub(" ", clean).strip()


def _extract_target_hashtag(target_context: str) -> Optional[str]:
    """Extract the target hashtag name from a target_context like 'hashtag:KI'."""
    if target_context.startswith("hashtag:"):
        tag = target_context.split(":", 1)[1].strip().lstrip("#")
        return tag or None
    return None


class NLPFeatureExtractor:
    """Extracts semantic hashtag-hijacking metrics and DBSCAN text clusters locally."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL_NAME,
        cluster_eps: float = 0.22,
        cluster_min_samples: int = 2,
        min_cluster_text_len: int = 15,
        narrative_eps: float = 0.38,
        narrative_min_accounts: int = 3,
        min_narrative_text_len: int = 28,
        min_narrative_avg_sim: float = 0.62,
    ) -> None:
        self.model_name = model_name
        self.cluster_eps = cluster_eps
        self.cluster_min_samples = cluster_min_samples
        self.min_cluster_text_len = min_cluster_text_len
        self.narrative_eps = narrative_eps
        self.narrative_min_accounts = narrative_min_accounts
        self.min_narrative_text_len = min_narrative_text_len
        self.min_narrative_avg_sim = min_narrative_avg_sim
        self._model: Optional[SentenceTransformer] = None

    def _get_model(self) -> SentenceTransformer:
        """Lazily load the local multilingual sentence-transformers model."""
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def _encode(self, texts: Sequence[str]) -> np.ndarray:
        """Encode strings into L2-normalized dense embeddings (local in-memory only)."""
        if not texts:
            return np.empty((0, 0), dtype=np.float32)
        model = self._get_model()
        embeddings = model.encode(
            list(texts),
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(embeddings, dtype=np.float32)

    def extract_text_features(
        self,
        texts: Sequence[str],
    ) -> dict[str, Any]:
        """Compute lightweight lexical/repetition metrics across an account's texts."""
        cleaned = [_strip_urls(t) for t in texts if t and t.strip()]
        if not cleaned:
            return {
                "post_count": 0,
                "avg_text_length": 0.0,
                "unique_text_ratio": 1.0,
            }

        unique_lower = {t.lower() for t in cleaned}
        return {
            "post_count": len(cleaned),
            "avg_text_length": round(sum(len(t) for t in cleaned) / len(cleaned), 2),
            "unique_text_ratio": round(len(unique_lower) / len(cleaned), 4),
        }

    def extract_hashtag_features(
        self,
        records: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Compute average semantic hashtag-text similarity and heterogeneity for X records."""
        per_post = self.analyze_posts(records)
        hijacking_scores = [
            m["hashtag_hijacking_score"]
            for m in per_post.values()
            if m.get("hashtag_hijacking_score") is not None
        ]
        heterogeneities = [
            m["hashtag_heterogeneity"]
            for m in per_post.values()
            if m.get("hashtag_heterogeneity") is not None
        ]
        return {
            "avg_hashtag_hijacking_score": round(float(np.mean(hijacking_scores)), 4)
            if hijacking_scores
            else 0.0,
            "avg_hashtag_heterogeneity": round(float(np.mean(heterogeneities)), 4)
            if heterogeneities
            else 0.0,
        }

    def analyze_posts(
        self,
        posts: Sequence[Mapping[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        """Analyze all posts for hashtag hijacking, tight Spintax DBSCAN clusters, and semantic narrative clusters.

        Returns:
            Mapping of ``post_id`` -> dictionary of NLP metrics (no raw embeddings).
        """
        if not posts:
            return {}

        results: dict[str, dict[str, Any]] = {}
        for post in posts:
            pid = str(post["post_id"])
            results[pid] = {
                "cluster_id": None,
                "cluster_size": 0,
                "cluster_account_count": 0,
                "narrative_cluster_id": None,
                "narrative_cluster_size": 0,
                "narrative_account_count": 0,
                "narrative_avg_similarity": None,
                "hashtag_count": len(post.get("hashtags") or []),
                "target_hashtag_similarity": None,
                "avg_hashtag_text_similarity": None,
                "hashtag_heterogeneity": None,
                "hashtag_hijacking_score": 0.0,
            }

        # 1. Semantic hashtag-to-text similarity & hashtag heterogeneity (for X posts)
        self._compute_x_hashtag_semantics(posts, results)

        # 2. Tight Spintax/copy-paste DBSCAN + broader LLM narrative clustering (reusing embeddings)
        self._compute_dbscan_clusters(posts, results)

        return results

    def _compute_x_hashtag_semantics(
        self,
        posts: Sequence[Mapping[str, Any]],
        results: dict[str, dict[str, Any]],
    ) -> None:
        """Compute cosine similarity between X post body and hashtags plus hashtag spread."""
        x_posts = [p for p in posts if p.get("platform") == "x"]
        if not x_posts:
            return

        # Collect all unique strings to encode in a single batched pass
        body_texts: dict[str, str] = {}
        unique_tags: dict[str, str] = {}

        for post in x_posts:
            pid = str(post["post_id"])
            body = _strip_hashtags_and_urls(str(post.get("text") or ""))
            body_texts[pid] = body

            tags = list(post.get("hashtags") or [])
            target_tag = _extract_target_hashtag(str(post.get("target_context") or ""))
            if target_tag:
                unique_tags[target_tag.lower()] = _humanize_hashtag(target_tag)
            for tag in tags:
                if tag:
                    unique_tags[tag.lower()] = _humanize_hashtag(tag)

        # Encode unique body texts and unique hashtags
        body_pids = [pid for pid, txt in body_texts.items() if txt]
        body_vec_map: dict[str, np.ndarray] = {}
        if body_pids:
            body_vecs = self._encode([body_texts[pid] for pid in body_pids])
            for pid, vec in zip(body_pids, body_vecs):
                body_vec_map[pid] = vec

        tag_keys = list(unique_tags.keys())
        tag_vec_map: dict[str, np.ndarray] = {}
        if tag_keys:
            tag_vecs = self._encode([unique_tags[k] for k in tag_keys])
            for key, vec in zip(tag_keys, tag_vecs):
                tag_vec_map[key] = vec

        for post in x_posts:
            pid = str(post["post_id"])
            body_vec = body_vec_map.get(pid)
            raw_tags = [str(t) for t in (post.get("hashtags") or []) if t]
            unique_post_tags = list(dict.fromkeys(t.lower() for t in raw_tags))
            target_tag = _extract_target_hashtag(str(post.get("target_context") or ""))

            target_sim: Optional[float] = None
            if body_vec is not None and target_tag and target_tag.lower() in tag_vec_map:
                target_sim = float(np.dot(body_vec, tag_vec_map[target_tag.lower()]))

            tag_sims: list[float] = []
            if body_vec is not None:
                for t_key in unique_post_tags:
                    if t_key in tag_vec_map:
                        tag_sims.append(float(np.dot(body_vec, tag_vec_map[t_key])))
            avg_tag_sim = float(np.mean(tag_sims)) if tag_sims else None

            # Semantic spread (heterogeneity) between multiple hashtags in the same post
            heterogeneity = 0.0
            valid_tag_vecs = [tag_vec_map[k] for k in unique_post_tags if k in tag_vec_map]
            if len(valid_tag_vecs) >= 2:
                pair_distances = [
                    float(1.0 - np.dot(v1, v2))
                    for v1, v2 in itertools.combinations(valid_tag_vecs, 2)
                ]
                heterogeneity = float(np.mean(pair_distances))

            # Combined hashtag-hijacking score in [0.0, 1.0]
            # High when text is off-topic relative to target hashtag AND/OR stuffed with diverse unrelated hashtags
            off_topic_component = (
                max(0.0, min(1.0, (0.32 - target_sim) / 0.32))
                if target_sim is not None
                else 0.0
            )
            hetero_component = (
                max(0.0, min(1.0, (heterogeneity - 0.35) / 0.45))
                if len(unique_post_tags) >= 3
                else 0.0
            )
            stuffing_component = max(0.0, min(1.0, (len(unique_post_tags) - 3) / 4.0))

            hijacking_score = (
                0.45 * off_topic_component
                + 0.30 * hetero_component
                + 0.25 * stuffing_component
            )

            results[pid].update(
                {
                    "hashtag_count": len(unique_post_tags),
                    "target_hashtag_similarity": round(target_sim, 4)
                    if target_sim is not None
                    else None,
                    "avg_hashtag_text_similarity": round(avg_tag_sim, 4)
                    if avg_tag_sim is not None
                    else None,
                    "hashtag_heterogeneity": round(heterogeneity, 4),
                    "hashtag_hijacking_score": round(float(hijacking_score), 4),
                }
            )

    def _compute_dbscan_clusters(
        self,
        posts: Sequence[Mapping[str, Any]],
        results: dict[str, dict[str, Any]],
    ) -> None:
        """Cluster identical/Spintax texts per target AND wider LLM narrative clusters per platform."""
        # Pre-encode all eligible texts once per platform (embeddings stay in RAM only)
        by_platform: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
        for post in posts:
            platform = str(post.get("platform") or "unknown")
            target_context = str(post.get("target_context") or "unknown")
            cleaned = _strip_urls(str(post.get("text") or ""))
            if len(cleaned) >= self.min_cluster_text_len:
                by_platform[platform].append(
                    (str(post["post_id"]), str(post["account_id"]), target_context, cleaned)
                )

        for platform, plat_items in by_platform.items():
            if len(plat_items) < self.cluster_min_samples:
                continue

            plat_embeddings = self._encode([item[3] for item in plat_items])

            # --- A. Tight Spintax / near-duplicate clustering per (platform, target_context) ---
            by_ctx_idx: dict[str, list[int]] = defaultdict(list)
            for idx, (_, _, target_context, _) in enumerate(plat_items):
                by_ctx_idx[target_context].append(idx)

            for target_context, idxs in by_ctx_idx.items():
                if len(idxs) < self.cluster_min_samples:
                    continue
                sub_emb = plat_embeddings[idxs]
                labels = DBSCAN(
                    eps=self.cluster_eps,
                    min_samples=self.cluster_min_samples,
                    metric="cosine",
                ).fit_predict(sub_emb)

                cluster_members: dict[int, list[tuple[str, str]]] = defaultdict(list)
                for local_i, label in enumerate(labels):
                    if int(label) != -1:
                        pid, aid, _, _ = plat_items[idxs[local_i]]
                        cluster_members[int(label)].append((pid, aid))

                for label, members in cluster_members.items():
                    distinct_accounts = {aid for _, aid in members}
                    if len(distinct_accounts) < 2:
                        continue
                    cluster_id = f"{platform}:{target_context}:c{label}"
                    for pid, _ in members:
                        results[pid]["cluster_id"] = cluster_id
                        results[pid]["cluster_size"] = len(members)
                        results[pid]["cluster_account_count"] = len(distinct_accounts)

            # --- B. Broader semantic narrative clustering across platform (LLM-paraphrased coordination) ---
            narr_idxs = [
                idx
                for idx, (_, _, _, cleaned) in enumerate(plat_items)
                if len(cleaned) >= self.min_narrative_text_len
            ]
            if len(narr_idxs) < self.narrative_min_accounts:
                continue

            narr_emb = plat_embeddings[narr_idxs]
            narr_labels = DBSCAN(
                eps=self.narrative_eps,
                min_samples=self.narrative_min_accounts,
                metric="cosine",
            ).fit_predict(narr_emb)

            narr_members: dict[int, list[int]] = defaultdict(list)
            for local_i, label in enumerate(narr_labels):
                if int(label) != -1:
                    narr_members[int(label)].append(local_i)

            for label, local_indices in narr_members.items():
                pids_aids = [
                    (plat_items[narr_idxs[li]][0], plat_items[narr_idxs[li]][1])
                    for li in local_indices
                ]
                distinct_accounts = {aid for _, aid in pids_aids}
                if len(distinct_accounts) < self.narrative_min_accounts:
                    continue

                # Compute average pairwise cosine similarity inside the narrative cluster
                sub = narr_emb[local_indices]
                sim_mat = np.matmul(sub, sub.T)
                n = len(local_indices)
                if n > 1:
                    tri_sum = float(np.sum(sim_mat) - np.trace(sim_mat))
                    avg_sim = tri_sum / (n * (n - 1))
                else:
                    avg_sim = 1.0
                if avg_sim < self.min_narrative_avg_sim:
                    continue

                narr_id = f"{platform}:narrative:n{label}"
                for pid, _ in pids_aids:
                    results[pid]["narrative_cluster_id"] = narr_id
                    results[pid]["narrative_cluster_size"] = len(pids_aids)
                    results[pid]["narrative_account_count"] = len(distinct_accounts)
                    results[pid]["narrative_avg_similarity"] = round(avg_sim, 4)
