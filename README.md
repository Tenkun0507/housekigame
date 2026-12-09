# Gem Market Simulator

宝石市場のルールを変更し、適応型AIで大量対戦・分析するための実験サイト。GitHub Pages版とPython版の両方を収録。

## GitHub Pagesで使う

このリポジトリをGitHubへpushすると、`pages.yml` がサイトを自動公開する。

1. GitHubのリポジトリで `Settings` → `Pages` を開く
2. `Build and deployment` のSourceを `GitHub Actions` にする
3. `Actions` の `deploy-github-pages` が完了するのを待つ
4. 表示されたURLを開く

サイトでは主要ルールを入力欄から変更でき、詳細ルールはJSONで直接編集できる。計算はPyodideを使ってブラウザ内で行うため、結果や設定が外部サーバーへ送信されることはない。

- 3・4・5人戦をチェック式で選択
- 6色×17マスの市場得点を表から直接編集
- 名勝負候補を5試合抽出
- シード値と人数から全手番を再現
- 白セットの必要個数・得点と5色セット得点を画面から変更
- AIは単独勝利を共通目標とし、同率首位を低く評価
- 「AI解析パック」で使用ルール・全体集計・名勝負5件の全手番を1ファイルに出力

## できること

- 3〜5人戦など複数人数を一括比較
- 各色の17マス相場表を編集
- 人数別の市場在庫を編集
- カード構成、ダイス、ワイルドを編集
- 紫の初期個数・点数・移動量を編集
- 1手番に操作できる色数を1色／2色で変更
- 同色・異色支払いの移動量を変更
- 白セット・5色セットの点数を変更
- カード枚数終了・市場枯渇終了を変更
- 各色を除いた反実仮想で「勝敗を左右した割合」を集計
- 座席勝率、カード位置、紫消費、相場操作対象、名勝負候補を出力

## 実行

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python simulate.py configs/condition_e.json --games 1000
python analyze.py results/condition-e-games.jsonl
python compare.py results/condition-e-analysis.json results/another-rule-analysis.json
```

`--games`は人数ごとの試合数。3・4・5人で各1,000戦なら合計3,000戦になる。
`compare.py` は複数案の紫消費率、終盤逆転率、各色の勝敗関与率をMarkdown表にする。

## ルール変更

`configs/condition_e.json`を複製し、名前と変更したい値だけ編集する。比較時は乱数シードと試合数を揃える。

`dice_bonus_first_two` はカード列の左から1番目・2番目に加えるダイス値。例 `[2, 1]`。

独自カード構成を使う場合：

```json
"cards": {
  "specs": [
    {"gems": "RB", "dice": 0, "wild": 0, "count": 2},
    {"gems": "", "dice": 3, "wild": 0, "count": 1}
  ]
}
```

文字は `R=赤, B=青, G=緑, Y=黄, K=黒, W=白`。黒を印刷報酬に含めたくない場合はKを使わない。

## GitHubでの運用

GitHub Actionsはpush時に各人数10戦だけ行い、設定ミスやクラッシュを検出する。ブラウザ版でも1万戦を実行できるが端末性能によって時間がかかるため、大規模比較はPython版も選べる。

## 壁打ち用に共有するファイル

基本は次の2つで十分。

1. 使用した `configs/*.json`
2. `results/*-analysis.json`

面白い一戦を詳しく見る場合は `results/*-games.jsonl` も共有する。

## 注意

AI対戦は人間同士の面白さを直接証明しない。数値はルール案の異常、偏り、極端な展開を発見するための材料として使う。
