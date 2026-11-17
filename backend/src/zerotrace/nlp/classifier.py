"""Complaint classifier: one-vs-rest logistic regression on TF-IDF with per-label Platt
calibration (plan decision 12; TRD D2 pick E structure: rules + model + review queue).

Multi-label output: every category gets an independent calibrated probability. The primary
label is the highest; labels above `secondary_threshold` are kept as secondary labels.
The model never predicts Unclassified/Novel; that label is assigned by the review logic.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support
from sklearn.pipeline import FeatureUnion

from zerotrace import config
from zerotrace.nlp.taxonomy import Taxonomy

SECONDARY_THRESHOLD = 0.5


def _features() -> FeatureUnion:
    return FeatureUnion([
        ("w", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=2)),
        ("c", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=3)),
    ])


def time_split(times: list[datetime], train_years: float = 15, val_years: float = 2,
               total_years: float = 19) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Index arrays for train / validation / test by position in the observed time span
    (years 1-15, 16-17, 18-19 of 19 scaled to the span actually present)."""
    t0, t1 = min(times), max(times)
    span = (t1 - t0) / total_years
    a, b = t0 + span * train_years, t0 + span * (train_years + val_years)
    arr = np.array(times, dtype="datetime64[s]")
    a64, b64 = np.datetime64(a, "s"), np.datetime64(b, "s")
    return np.where(arr < a64)[0], np.where((arr >= a64) & (arr < b64))[0], np.where(arr >= b64)[0]


@dataclass
class Prediction:
    probs: dict[str, float]
    primary: str
    confidence: float
    secondary: list[tuple[str, float]] = field(default_factory=list)


class ComplaintClassifier:
    def __init__(self, classes: list[str], taxonomy_version: str):
        self.classes = classes
        self.taxonomy_version = taxonomy_version
        self.features = _features()
        self.models: dict[str, LogisticRegression] = {}
        self.platt: dict[str, LogisticRegression] = {}
        self.version = "unfitted"
        self.metadata: dict = {}

    # -- training
    def fit(self, texts: list[str], labels: list[str], val_texts: list[str] | None = None,
            val_labels: list[str] | None = None) -> ComplaintClassifier:
        x = self.features.fit_transform(texts)
        y = np.array(labels)
        for c in self.classes:
            lr = LogisticRegression(C=10.0, class_weight="balanced", max_iter=2000)
            lr.fit(x, (y == c).astype(int))
            self.models[c] = lr
        if val_texts:
            xv, yv = self.features.transform(val_texts), np.array(val_labels)
            for c in self.classes:
                target = (yv == c).astype(int)
                if target.sum() >= 5 and (1 - target).sum() >= 5:
                    scores = self.models[c].decision_function(xv).reshape(-1, 1)
                    self.platt[c] = LogisticRegression(C=1e6).fit(scores, target)
        digest = hashlib.sha1("\n".join(texts[:200]).encode()).hexdigest()[:8]
        self.version = f"lr-ovr-{len(texts)}-{digest}"
        return self

    # -- inference
    def predict_proba(self, texts: list[str]) -> np.ndarray:
        x = self.features.transform(texts)
        out = np.zeros((len(texts), len(self.classes)))
        for j, c in enumerate(self.classes):
            s = self.models[c].decision_function(x)
            out[:, j] = (self.platt[c].predict_proba(s.reshape(-1, 1))[:, 1]
                         if c in self.platt else self.models[c].predict_proba(x)[:, 1])
        return out

    def predict(self, texts: list[str]) -> list[Prediction]:
        probs = self.predict_proba(texts)
        res = []
        for row in probs:
            order = np.argsort(-row)
            top = self.classes[order[0]]
            res.append(Prediction(
                probs={c: float(p) for c, p in zip(self.classes, row, strict=True)},
                primary=top, confidence=float(row[order[0]]),
                secondary=[(self.classes[i], float(row[i])) for i in order[1:]
                           if row[i] >= SECONDARY_THRESHOLD]))
        return res

    # -- persistence
    def save(self, directory: Path | None = None) -> Path:
        d = Path(directory or config.DATA_DIR / "models")
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"classifier_{self.version}.joblib"
        joblib.dump(self, path)
        (d / f"classifier_{self.version}.json").write_text(
            json.dumps(self.metadata, indent=1, sort_keys=True, default=str))
        return path

    @staticmethod
    def load(path: Path) -> ComplaintClassifier:
        return joblib.load(path)


def evaluate(clf: ComplaintClassifier, texts: list[str], labels: list[str]) -> dict:
    pred = [p.primary for p in clf.predict(texts)]
    p, r, f, s = precision_recall_fscore_support(
        labels, pred, labels=clf.classes, zero_division=0)
    per = {c: {"precision": float(p[i]), "recall": float(r[i]), "f1": float(f[i]),
               "support": int(s[i])} for i, c in enumerate(clf.classes)}
    present = [c for c in clf.classes if per[c]["support"] > 0]
    return {"per_class": per, "macro_f1": float(np.mean([per[c]["f1"] for c in present])),
            "n": len(labels), "accuracy": float(np.mean(np.array(pred) == np.array(labels)))}


def train_from_rows(rows: list[dict], tax: Taxonomy) -> tuple[ComplaintClassifier, dict]:
    """rows: dicts with text, received_at, label (legacy training label already mapped to a
    category), optional true_label (evaluation only). Returns (model, report)."""
    rows = [r for r in rows if r["label"] in tax.trainable]
    times = [r["received_at"] for r in rows]
    tr, va, te = time_split(times)
    txt = lambda ix: [rows[i]["text"] for i in ix]  # noqa: E731
    lab = lambda ix: [rows[i]["label"] for i in ix]  # noqa: E731
    clf = ComplaintClassifier(tax.trainable, tax.version)
    clf.fit(txt(tr), lab(tr), txt(va), lab(va))
    report = {
        "split": {"train": len(tr), "validation": len(va), "test": len(te)},
        "validation": evaluate(clf, txt(va), lab(va)),
        "test_vs_training_labels": evaluate(clf, txt(te), lab(te)),
    }
    with_truth = [i for i in te if rows[i].get("true_label")]
    if with_truth:
        report["test_vs_ground_truth"] = evaluate(
            clf, txt(with_truth), [rows[i]["true_label"] for i in with_truth])
    clf.metadata = {
        "version": clf.version, "taxonomy_version": tax.version,
        "training_window": [str(min(times[i] for i in tr)), str(max(times[i] for i in tr))],
        "test_window": [str(min(times[i] for i in te)), str(max(times[i] for i in te))],
        "metrics": {k: (v["macro_f1"] if isinstance(v, dict) and "macro_f1" in v else v)
                    for k, v in report.items()},
    }
    return clf, report


def report_markdown(report: dict, clf: ComplaintClassifier) -> str:
    lines = ["# Classifier report", "",
             f"Model `{clf.version}`, taxonomy v{clf.taxonomy_version}.",
             f"Split (time-ordered, years 1-15 / 16-17 / 18-19 scaled to the data): {report['split']}.",
             "Training labels are the historical (legacy) labels mapped to taxonomy v1; about 8% are noisy by design.", ""]
    for key, title in (("validation", "Validation"), ("test_vs_training_labels", "Test vs legacy labels"),
                       ("test_vs_ground_truth", "Test vs synthetic ground truth")):
        if key not in report:
            continue
        r = report[key]
        lines += [f"## {title} (n={r['n']}, accuracy {r['accuracy']:.3f}, macro-F1 {r['macro_f1']:.3f})", "",
                  "| category | precision | recall | F1 | support |", "|---|---|---|---|---|"]
        lines += [f"| {c} | {v['precision']:.3f} | {v['recall']:.3f} | {v['f1']:.3f} | {v['support']} |"
                  for c, v in r["per_class"].items()]
        lines.append("")
    return "\n".join(lines)
