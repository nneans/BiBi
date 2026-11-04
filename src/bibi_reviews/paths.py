"""Project folder layout. Every script takes its locations from here, so a rename touches one file.

1_ingest         CSV -> review DB (the ledger)            2_preprocessing  DB -> analysis files
3_kcelectra      KcELECTRA post-training (frozen encoder)  4_gold           gold for training and scoring
5_classifier     ②③ Kiwi units + shared LoRA aspect/sentiment model (training, CV, the model)
6_analysis       ③-⑥ per product: classify -> KURE -> BERTopic     7_report  framework figure, statistics
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# configs: the review DB address (bibi_reviews.db_config) and the model's 13 aspects (bibi_reviews.aspect_schema)
DATABASE_CONFIG = ROOT / 'configs' / 'database.json'
ASPECTS_CONFIG = ROOT / 'configs' / 'aspects.json'

# step 1: every delivered CSV (raw/, listed in raw/deliveries.json) goes into the review DB, the ledger
INGEST = ROOT / '1_ingest'
RAW = INGEST / 'raw'
DELIVERIES = RAW / 'deliveries.json'
RAW_CSV = RAW / '리뷰데이터(2025.01.01~2026.10.13).csv'  # the first delivery
RAW_AUDIT = RAW / 'audit'
DB = INGEST
DB_FILES = DB / 'db'  # PostgreSQL backups, web uploads

# step 2: the DB's reviews -> analysis files (2_preprocessing/preprocess.py)
PREPROCESS = ROOT / '2_preprocessing'
PROCESSED = PREPROCESS / 'output'
REVIEWS_NORMAL = PROCESSED / 'reviews_normal.parquet'
CANONICAL_DIR = PROCESSED / 'canonical_products'
CANONICAL_REVIEWS = CANONICAL_DIR / 'reviews_normal_canonical.parquet'
PRODUCT_NAMES = CANONICAL_DIR / 'product_name_mapping.csv'  # every product_id, its display name and review count
ANALYSIS_TEXT = PROCESSED / 'analysis_text.parquet'  # review_id -> analysis_text (text_clean), purchase_id

# local only, not in the repository: draft product categories (archive/)
ARCHIVE = ROOT / 'archive'
PRODUCT_CATEGORIES = ARCHIVE / 'preprocessing' / 'category-draft' / 'product-categories.json'  # draft 상품군

# step 3: KcELECTRA post-trained on our reviews; frozen-encoder/ is what every later step loads
BACKBONE = ROOT / '3_kcelectra'
BACKBONE_ENCODER = BACKBONE / 'frozen-encoder'
BASE_KCELECTRA = (Path.home() / '.cache/huggingface/hub/models--beomi--KcELECTRA-base-v2022/snapshots/'
                  '568fe985a10c013c8f605e3c80a199413bbe9d00')

# step 4: gold
GOLD_DIR = ROOT / '4_gold'
GOLD = GOLD_DIR / 'gold-300' / 'gold-300-final.json'
SAME_MEANING = GOLD_DIR / 'same-meaning' / 'judgments.json'

# step 5: shared LoRA + aspect / per-aspect sentiment heads on the frozen encoder (bibi_reviews.joint_lora)
CLASSIFIER = ROOT / '5_classifier'
BASELINE_JOINT_MODEL = CLASSIFIER / 'model'
JOINT_MODEL = CLASSIFIER / 'models' / 'expanded-3498-factual-expiry-v2-20261105'

# step 6: per-product analysis
ANALYSIS = ROOT / '6_analysis'
KURE_V1 = (Path.home() / '.cache/huggingface/hub/models--nlpai-lab--KURE-v1/snapshots/'
           '8b418a58414668e75532ed045c22d9ca018ae2b2')

# step 7
REPORT = ROOT / '7_report'
STATISTICS = REPORT / 'statistics'
FRAMEWORK = REPORT / 'framework'
