cd "C:/Users/MingyunKang/Desktop/2026/06. BiBi"
ORIG="$HOME/.cache/huggingface/hub/models--beomi--KcELECTRA-base-v2022/snapshots/568fe985a10c013c8f605e3c80a199413bbe9d00"
POST="3_kcelectra/frozen-encoder"
OUT=5_classifier/results/cv/ablation
run() { # name base lr seed extra
  f="$OUT/$1-lr$3-s$4.json"; [ -f "$f" ] && return
  echo "=== $f $(date +%T)"
  python 5_classifier/cv.py --data 5_classifier/data/gold-units.jsonl --output "$f" --epochs 60 --balance-aspects \
    --device cuda --base "$2" --lr "$3" --seed "$4" $5 2>&1 | grep -E '^\{"epochs": 60, "aspect|wrote|Error|error' 
}
for s in 20261029 1 2; do
  run post-lora "$POST" 3e-4 $s ""
  run orig-lora "$ORIG" 3e-4 $s ""
  for lr in 3e-4 1e-3 3e-3; do
    run post-head "$POST" $lr $s "--no-lora"
    run orig-head "$ORIG" $lr $s "--no-lora"
  done
done
echo DONE $(date +%T)
