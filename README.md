# VoiSona 日本語マニュアルの非公式アーカイブ

[オフライン目次](docs/index.md) · [公式マニュアル](https://manual.voisona.com/ja)

Song（PC・iOS）と Talk（PC）の日本語ページと本文画像を保存します。
サイトマップと本文リンクを併用し、言語のない ID 形式の URL はパンくずで日本語版を判定します。
英語版、外部サイト、動画、インストーラーはリンクのみです。原文・画像の権利は各権利者に帰属します。

## 更新方法

Python 3.10 以上で実行してください。

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python voisona_spider.py
python voisona_spider.py --offline
```

- 通常は HTML を再確認し、保存済み画像は SHA-256 が一致すれば再利用します。画像の再確認には `--refresh-images` を使います。
- `--offline` は保存データだけで再生成・検証します。`--output DIR` と `--workers 1..8` で保存先と並列数を設定できます。
- `docs/pages/` は閲覧用 Markdown、`docs/raw/` は取得 HTML、`docs/images/` は画像です。`docs/manifest.json` に URL とハッシュを記録します。
- Talk の旧リンクはスタイルと ACC の説明を含む節に補正します。仮ページも目次で区別します。
- 取得・検証エラーは `docs/errors.json` に出力し、既存のアーカイブを維持します。旧ファイルは自動削除しません。
- GitHub Actions は月・水・土の 08:00 UTC、手動実行、クローラー更新時に動作します。`bash start.sh` は変更があるときだけ docs をコミットします。
