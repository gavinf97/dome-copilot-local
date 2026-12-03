# DOME field guide for schema v1.0.0

<!-- Built by scripts/build_field_guide.py. Do not edit by hand: change the questionnaire
     and build again. Source: dome-questionnaire.yml, sha256 a321b10d9d96c043e575d842870e49f16aa8f2cd409c16a2ba479b0009e0056e -->

The questions come from `dome-questionnaire.yml` of IFCA dome-copilot (Apache-2.0),
the same questions DOME Copilot asks. They are quoted as written. The schema line under each
field is its description in DOME schema v1.0.0.

How to use it:

- Answer every question of a field in one plain text answer, in the format shown.
- Write `Not enough information is available` when the paper says nothing for the field.
- Give each answer a `source`, an exact `quote` from the paper and a `confidence`, as SKILL.md says.

Fields in order:

- Data: `dataset/provenance`, `dataset/splits`, `dataset/redundancy`, `dataset/availability`
- Optimisation: `optimization/algorithm`, `optimization/meta`, `optimization/encoding`, `optimization/parameters`, `optimization/features`, `optimization/fitting`, `optimization/regularization`, `optimization/config`
- Model: `model/interpretability`, `model/output`, `model/duration`, `model/availability`
- Evaluation: `evaluation/method`, `evaluation/measure`, `evaluation/comparison`, `evaluation/confidence`, `evaluation/availability`

## Publication

Fill these from `resolve_publication.py`, not from the paper. Tags are the one part you write.

- `publication/title` (Title): Provide the title of the article.
- `publication/authors` (Authors): Name the authors who contributed to the article.
- `publication/journal` (Publication Journal): Provide the name of the journal or conference.
- `publication/year` (Publication Year): Provide the year of the publication.
- `publication/pmid` (PMID): Provide the PubMed ID.
- `publication/pmcid` (PMCID): Provide the PubMed Central ID.
- `publication/doi` (DOI): Provide the DOI of the published article.
- `publication/tags` (Tags): Produce descriptive keywords.
  - Guidance: Provide a mix of domain-specific terms and technical AI/ML approaches. Avoid generic AI/ML terms like "accuracy", or "sensitivity".
  - Format: Tags bulleted list of maximum 7 tags, with no Markdown styling introducing it.

## Data (`dataset`)

### `dataset/provenance`: Dataset Source

Identify the origin, volume, and history of the data.

Schema v1.0.0: [D2] Describe the origin and composition of the dataset: source database(s), number of samples, class labels, and any prior use in the literature.

1. What is the specific name and source of the dataset?
   - Guidance: Identify databases, publications, or experimental sources. Examples include public repositories, previous literature, or author-generated data.
   - Format: Data Source Name: [Name].
   - If there are several: Provide a bulleted list for each unique source identified (e.g. primary training source vs secondary validation source).
2. Provide a breakdown of N total data points.
   - Guidance: Extract the total sample size across all datasets used.
   - Format: Total Data Points: [Exact integer, e.g. N=10,500]. Do not provide only percentages.
   - If there are several: List the count for each dataset separately in a bulleted format.
3. Has this dataset been used in previous publications or benchmarks?
   - Guidance: Look for references to established benchmarks or citations of prior community use.
   - Format: Previous Use: [Yes/No + Info/Citation].
   - If there are several: Specify the community use for each dataset in a bulleted list if available.

### `dataset/splits`: Dataset Splits

Detail on how data was partitioned.

Schema v1.0.0: [D4] Describe how the data were split into training, validation, and test sets, including sizes, stratification, and any balancing strategies applied.

1. How many splits were created?
   - Guidance: Identify sets such as Training, Testing, Validation, or independent hold-out sets.
   - Format: Number of Splits: [List names].
2. What are the exact numerical counts for each split?
   - Guidance: Extract integer values. Prioritize raw counts over percentages.
   - Format: Split Counts: [Train: N, Test: N, Validation: N].
   - If there are several: If different split strategies were used for different models/datasets, list each breakdown in a separate bullet.
3. What is the class distribution or balance within each split?
   - Guidance: Look for the ratio of samples per category (e.g. case vs control).
   - Format: Class Distribution: [Label: N, Label: N] or descriptive summary.
   - If there are several: Provide the distribution for each split (Train, Test, Val) as separate entries.

### `dataset/redundancy`: Dataset Independence (Redundancy)

Make an assessment of data leakage.

Schema v1.0.0: [D3] Describe how sequence, structural, or other redundancy in the dataset was assessed and/or reduced (e.g. cd-hit, BLAST threshold). State 'Not reported' if not addressed.

1. What methodology was used to ensure non-redundancy between splits?
   - Guidance: Examples include identity thresholds, group-level partitioning, or time-series splitting.
   - Format: Redundancy Methodology: [Description].
2. Are the training and test sets strictly independent?
   - Guidance: Evaluate mentions of overlaps or steps taken to prevent leakage.
   - Format: Independent Sets: [Yes/No] + [Evidence].
3. How was this independence enforced?
   - Guidance: Identify specific filters or logical rules used during partitioning.
   - Format: Independence Enforcement: [Description].
   - If missing: Not enough information is available

### `dataset/availability`: Dataset Availability

Comment on the public access to the specific data used.

Schema v1.0.0: [D1] Is the dataset publicly available? State yes/no and provide a URL or access instructions if yes.

1. Is the dataset (specifically the splits used) publicly available?
   - Guidance: Verify if the processed data or partitions are accessible.
   - Format: Dataset Publicly Available: [Yes/No].
2. Provide the direct URL and specific License type.
   - Guidance: Look for repository links and licensing terms (e.g. CC-BY).
   - Format: Dataset URL/License: [URL] | [License].
   - If there are several: List the URL and License for each dataset in a bulleted list.

## Optimisation (`optimization`)

### `optimization/algorithm`: Optimization Algorithm

Comment on the machine learning methods employed.

Schema v1.0.0: [O1] Name and brief description of the machine learning algorithm(s) used (e.g. Random Forest, SVM with RBF kernel, LSTM).

1. What specific class of ML algorithm is used?
   - Guidance: Identify the model architecture (e.g. Random Forest, CNN, Transformer). Caution: Do not conflate data encoding or feature vectorization steps (e.g. k-mers, Z-scales) with the primary algorithm class.
   - Format: ML Algorithm Class: [Name].
   - If there are several: Provide a bulleted list identifying each unique algorithm class mentioned.
2. Is the algorithm a novel contribution or an application of existing methods?
   - Guidance: Determine if the paper proposes a brand-new framework or applies existing tools to a new problem.
   - Format: Algorithm Novelty: [Novel Algorithm / Application of existing method].

### `optimization/meta`: Meta-predictor

Comment on the ensemble or stacked model architectures.

Schema v1.0.0: [O8] Was a meta-learning or ensemble strategy used? State yes/no and describe if yes.

1. Does the model use outputs from other AI/ML models as input?
   - Guidance: Look for indicators of ensemble learning or stacking.
   - Format: Meta-predictor: [Yes/No].
2. List the specific constituent algorithms.
   - Guidance: Identify the individual base learners in the ensemble.
   - Format: Constituent Algorithms as bulleted list.

### `optimization/encoding`: Data Encoding

Comment on the feature engineering and pre-processing.

Schema v1.0.0: [O3] Describe how the input data were encoded or represented as numerical feature vectors for use in the model.

1. How was raw data pre-processed and encoded?
   - Guidance: Examples include Normalization, One-Hot encoding, or domain-specific vectorization.
   - Format: Data Encoding Method: [Technical summary].
   - If there are several: If different encodings are used for different inputs/models, list each as a separate bullet.

### `optimization/parameters`: Input Parameters

Comment on the internal model parameters (weights).

Schema v1.0.0: [O5] Report the number of free parameters and/or key model parameters. State 'Not reported' if not available.

1. What is the count of learnable parameters (p) in the model?
   - Guidance: Refers to weights and biases. Do not confuse with hyperparameters.
   - Format: Parameter Count (p): [Numerical metric, e.g. 1.2M].
   - If there are several: Provide the parameter count for each model/architecture variant in a bulleted list.
2. How was the model architecture selected?
   - Guidance: Examples include Grid Search, Bayesian optimization, or manual tuning.
   - Format: Architecture Selection: [Summary of logic].

### `optimization/features`: Input Features

Comment on the input variables and dimensionality.

Schema v1.0.0: [O2] Describe the input features used: their type, dimensionality, and how they were derived or selected.

1. What is the exact number of input features (f)?
   - Guidance: Identify the dimensionality of the initial input vector.
   - Format: Number of Features (f): [Integer].
2. Was feature selection restricted to the training set only?
   - Guidance: Look for "nested cross-validation" or statements preventing leakage.
   - Format: Training-Restricted Selection: [Yes/No/Unclear].

### `optimization/fitting`: Fitting Method

Make an assessment of model complexity vs data volume.

Schema v1.0.0: [O6] Describe potential overfitting risks: compare training and test performance. State whether overfitting was assessed or ruled out.

1. Is the parameter count (p) larger than the training set size (N)?
   - Guidance: Compare learnable weights against the number of training samples.
   - Format: p > N: [Yes/No].
2. What specific evidence rules out over-fitting?
   - Guidance: Examples include Dropout, Early Stopping, or regularization.
   - Format: Over-fitting Evidence: [List].
   - If missing: Not enough information is available

### `optimization/regularization`: Regularization Method

Techniques applied to reduce generalization error and prevent over-fitting of the model.

Schema v1.0.0: [O7] Describe any regularization technique applied (e.g. L1/L2, dropout, early stopping). State 'No' or 'Not reported' if none.

1. What specific regularization techniques were applied during model optimization?
   - Guidance: Identify specific relevant regularization methods such as Dropout, L1/L2 weight decay, Early Stopping, Batch Normalization, or Data Augmentation.
   - Format: Regularization Techniques: [List].
   - If missing: Not enough information is available

### `optimization/config`: Configuration Available

Availability of experimental settings, hyper-parameters, and configuration files necessary for reproducibility, covering both external files and textual descriptions.

Schema v1.0.0: [O4] Are the final hyperparameter settings reported? State yes/no and list the key hyperparameters and their values if yes.

1. Provide information available on the model configuration and any related URL or file locations mentioned in the text. Additionally provide any corresponding configuration licensing information where available.
   - Guidance: Extract the direct URL for configuration files availability or identify the specific text section or table where these details are provided.
   - Format: Configuration Source: [URL] | [License] OR [Specific Text Section/Table].
   - If missing: Not enough information is available

## Model (`model`)

### `model/interpretability`: Interpretability

Comment on the explainability of predictions.

Schema v1.0.0: [M2] Describe the interpretability of the model. Use terms such as 'transparent', 'black box', or describe any post-hoc explanation approaches used.

1. Is the model inherently interpretable or a black-box?
   - Guidance: Simple classical models are typically transparent; deep networks are typically black-boxes.
   - Format: Model Interpretability: [Transparent/Black-box].
   - If there are several: If an ensemble contains both types, list each component's interpretability in a bulleted list.
2. Were specific XAI methods used?
   - Guidance: Examples include Feature Importance scores or specific explainability algorithms.
   - Format: XAI Methods: [Name or None].

### `model/output`: Output

Comment on the the nature of the prediction.

Schema v1.0.0: [M3] Describe the model output (e.g. binary classification, multi-class, regression score, probability).

1. Is the model task e.g. Output Classification, Regression, or Generative?
   - Guidance: Determine the nature of the predicted value.
   - Format: Prediction Task: [Type].
2. What specifically is being predicted?
   - Guidance: Identify the target variable and units.
   - Format: Target Variable: [Description and units].
   - If there are several: If the model has multi-task outputs, list each target and its units as separate bullets.

### `model/duration`: Execution Time

Comment on the computational cost.

Schema v1.0.0: [M4] Report computational cost: training time, hardware used, or resource requirements. State 'Not reported' if not available.

1. What is the model training time vs inference time?
   - Guidance: Separate the time taken to build the model from the time required to predict for a single input.
   - Format: Execution Time: [Training: Time | Inference: Time/input].
   - If there are several: Provide training and inference timings for each model variant identified.
2. What hardware was used for these timings?
   - Guidance: Identify specific CPU, GPU, or TPU specifications.
   - Format: Hardware Used: [Name].

### `model/availability`: Software Availability

Comment on the access to code/tools.

Schema v1.0.0: [M1] Is the trained model (weights, code, or web service) publicly available? State yes/no and provide a URL if yes.

1. Is the source code released?
   - Guidance: Look for repositories such as GitHub, GitLab, or equivalent.
   - Format: Source Code Released: [Yes/No].
2. Provide the direct URL and License.
   - Guidance: Mandatory extraction of the code link and license type.
   - Format: Code URL/License: [Source: URL | License: Type].
   - If there are several: List URLs and Licenses for each repository or software component in a bulleted list.
3. Is there a simplified method to run the tool?
   - Guidance: Examples include Web Servers, Docker containers, or package managers. Priority: Search for 'Web Server' or 'Online Tool' mentions in the Abstract or 'Availability' sections.
   - Format: Simplified Run Method: [Tool Type: URL].
   - If there are several: List each unique tool or deployment method as a separate bullet point.

## Evaluation (`evaluation`)

### `evaluation/method`: Evaluation Method

Comment on the model validation strategy.

Schema v1.0.0: [E3] Describe the evaluation protocol: cross-validation strategy, use of an independent test set, or other validation approaches.

1. How was the method evaluated?
   - Guidance: Examples include k-fold Cross-Validation or Independent hold-out sets.
   - Format: Evaluation Strategy: [Name].
   - If there are several: List each validation method used (e.g. internal CV and external test set).

### `evaluation/measure`: Performance Measures

Comment on the metrics used.

Schema v1.0.0: [E2] List the performance metrics used (e.g. AUROC, MCC, F1, accuracy). Explain metric choice where relevant (e.g. for imbalanced datasets).

1. Which specific metrics are reported?
   - Guidance: Identify acronyms (e.g. AUC, F1, RMSE).
   - Format: Performance Metrics: [List of acronyms and any related metrics reported for the model].
   - If there are several: List each performance metric related to the respective models.

### `evaluation/comparison`: Methods Comparison

Comment on the benchmarking.

Schema v1.0.0: [E4] Is the method compared to baselines or prior state-of-the-art? List the methods compared and the outcome.

1. Was the method compared to publicly available tools or simpler baselines?
   - Guidance: Identify state-of-the-art tools or simpler baseline models used for comparison.
   - Format: Comparison Performed: [Yes/No] + [List of tools/baselines].
   - If there are several: Provide a clear bulleted list of each tool and baseline compared against.

### `evaluation/confidence`: Evaluation Confidence

Comment on the statistical robustness.

Schema v1.0.0: [E5] Are confidence intervals, statistical significance tests, or uncertainty estimates reported? Describe the approach or state 'Not reported'.

1. Are Confidence Intervals (CIs) or p-values reported?
   - Guidance: Check for error bars or statistical significance testing.
   - Format: Statistical Confidence: [CIs: Yes/No | p-values: Yes/No - for both provide any corresponding numerical values available].

### `evaluation/availability`: Evaluation Availability

Comment on the raw results access.

Schema v1.0.0: [E1] Are the evaluation results and/or code to reproduce them publicly available? State yes/no and provide a URL if yes.

1. Are the raw evaluation logs available?
   - Guidance: Check for access to prediction outputs or confusion matrices.
   - Format: Evaluation Logs source if in publication (e.g. supplementary), or URL and License if available online (e.g. on the code repository such as GitHub).
