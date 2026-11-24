# ZeroTrace AI flow

```mermaid
---
title: "ZeroTrace AI flow · PS-036 ABT-CPD Zero Customer Complaint (THEME-04 AI/ML & Predictive Decision Support) · Team Porygon: Shane Israel (lead), Aneesh S Nikam, Sham Sundar S K"
---
flowchart LR
    IN(["New complaint<br/>text + product, batch, serial, date"])

    subgraph S1["1 · Understand"]
        direction TB
        EX["ID extraction<br/>batch / serial / lot"]
        EM["Embeddings<br/>TF-IDF + SVD, 128-d, offline"]
        CL["Multi-label classifier<br/>logistic regression, calibrated"]
        RU["Safety keyword rules<br/>whole-word, biased to flag"]
        NV["Novelty detection<br/>distance to nearest past complaints"]
        EM --> CL
        EM --> NV
        RU --> CL
    end

    subgraph S2["2 · Connect"]
        direction TB
        CO["Correlation scorer<br/>lot x specificity, batch, line,<br/>supplier, time, text, category"]
        DEC{"Score above 0.55<br/>and matches incident's<br/>main shared entity?"}
        INC["Incident<br/>each link explained"]
        WL["Watch link<br/>human can merge"]
        CO --> DEC
        DEC -->|yes| INC
        DEC -->|weak overlap| WL
    end

    subgraph S3["3 · Act"]
        direction TB
        RS["Risk score<br/>uncertainty shown separately"]
        CK["Check engine<br/>ordered investigation checks"]
        RM["Remedy engine<br/>policy rules + approval tiers"]
        LLM["Optional LLM rewording<br/>+ fact lock, template fallback"]
        RM --> LLM
    end

    HUM{{"Human approval<br/>money, quarantine, safety,<br/>batch links, labels"}}

    subgraph S4["4 · Learn"]
        direction TB
        FB["Verified causes, merges,<br/>labels, outcomes"]
        TR["Retrain on history<br/>classifier, embeddings,<br/>novelty threshold"]
        PR["Monthly forecast<br/>shown only if it beats<br/>the seasonal baseline"]
        FB --> TR
        TR --> PR
    end

    IN --> EX
    IN --> EM
    IN --> RU
    EX --> CO
    CL --> CO
    NV --> CO
    INC --> RS
    INC --> CK
    INC --> RM
    RS --> HUM
    CK --> HUM
    LLM --> HUM
    WL --> HUM
    HUM --> FB
    TR -. updated models .-> EM
```
