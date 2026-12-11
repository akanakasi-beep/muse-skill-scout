# Skill Scout（スキル探し＋検品）

この道具は、Vercelのfind-skillsの発想を家の作法（検品の席を挟む）で作り直したものである。「探す → 検品レポート → 人が判断」の流れだけを持ち、インストールはしない。

## 何をする道具か

- 外のスキル置き場（skills.sh と GitHub）から、キーワードでスキル候補を探し、素性つきで一覧する。
- 候補を入れる前に、そのリポジトリを読み取りだけで静的検査し、検品レポートを出す。
- 土台は `bin/skill_scout.py`（Python 標準ライブラリのみ、通信は通常の urllib で環境プロキシに従う）。テレメトリはない。GitHub API は未認証の範囲で使うので、秘密情報は扱わない。

## 使い方

### 探す

```text
python3 ~/workspace/custom-skills/skill-scout/bin/skill_scout.py search <キーワード> [--limit N] [--json]
```

- skills.sh の候補（スキル単位、導入数つき）と、GitHub の候補（リポジトリ単位、スター順）を分けて出す。
- 各候補には、出所（リポジトリURL）、スター数、説明、最終更新（push 日）を付ける。取得できなかった項目は「不明」と正直に出る。
- `--json` で構造化出力になる。

### 検品する

```text
python3 ~/workspace/custom-skills/skill-scout/bin/skill_scout.py audit <owner/repo | GitHub URL> [--path <サブディレクトリ>]
```

- 対象リポジトリのファイル一覧と、対象スキルの SKILL.md 本文ほかテキストファイルを取得し、静的検査する。
- レポート（Markdown、標準出力）には次が載る: ファイル一覧、SKILL.md の概要（frontmatter、見出し、行数）、実行コマンド（シェルコードブロックと導入系コマンド）、通信先 URL のドメイン集計、触るファイル・パス（機微マーカーつき）、資格情報への言及、危険パターン（ダウンロードして即実行、eval、破壊的操作、sudo など）。
- リポジトリ直下に SKILL.md が無いモノレポでは、`--path skills/<名前>` のように対象スキルのディレクトリを指定する。SKILL.md が複数あって特定できない場合は、候補を列挙して止まる。
- 例: `audit vercel-labs/skills --path skills/find-skills`

## 作法

- **インストール機能は v1 に入っていない。** 探すことと検品することだけが仕事で、入れるかどうかはレポートを読んだ人が決める。入れる場合は家の通常の作法（人の承認、対象の隔離）に従う。
- audit は読み取りのみ。対象のコードは実行しないし、対象リポジトリには何も書き込まない。
- 検品レポートの「検出なし」は「安全」の証明ではない。静的検査は難読化や実行時の動的取得を見抜けない。レポートは判断材料であり、保証ではない。
- GitHub API は未認証（60回/時）なので、search の補完取得と audit は回数を食う。無駄に連打しない。レート制限に当たったら、リセット時刻がエラーメッセージに出るので、それを報告して待つ。
- 候補一覧は「推薦」ではない。スター数や導入数は素性の一部であって、品質や安全性の検印ではない。

## 限界

- 検索は skills.sh の API と GitHub のリポジトリ検索に依存する。どちらかが仕様変更や障害で落ちたら、その旨が注記として出て、取れた側だけで返す。
- GitHub 側の検索は「キーワード + skill」を名前・説明に含むリポジトリ検索なので、SKILL.md を持たないリポジトリも混ざる。混ざった候補は audit で SKILL.md が無いと判定される。
- audit のファイル一覧は GitHub のツリー API に依存し、巨大なリポジトリでは切り捨てられることがある。その場合はレポートに注意として出る。
- 検品の走査対象は対象スキルディレクトリ内のテキストファイル（1ファイル 256KB まで、最大40ファイル）。範囲外のファイルや、参照先リポジトリの中身までは見ない。

## 検証

2026-12-03、導入時に実走で確認した。

- `search pdf`（約9.7秒、終了コード0）: skills.sh の候補10件（例: anthropics/skills の pdf、スター203,609・導入数242,836・最終更新2026-12-01）と、GitHub の候補（リポジトリ単位）が、素性つきで返った。`search web --limit 3` も正常（約5.7秒）。
- `audit vercel-labs/skills --path skills/find-skills`（約2.2秒、終了コード0）: レポートが生成された。find-skills の SKILL.md が指示する `npx skills add <owner/repo@skill> -g -y`（グローバル＋自動承認の導入コマンド）を「実行コマンド」「実行・導入コマンド」として検出。危険パターンは検出なし、通信先は skills.sh のみ。本家 find-skills の「そのまま入れる」作法と、家の「検品を挟む」作法の差が、そのままレポートに出た。
- `audit tanis90/pdf-converter-mineru`（--path なし、直下の SKILL.md を自動特定、約2.4秒）: SKILL.md 134行目の `curl -fsSL https://cdn-mineru.openxlab.org.cn/open-api-cli/install.sh | sh` を危険パターン「ダウンロードして即実行（パイプ）」として検出した。検品の席が実際に要る理由の実例。
- `audit anthropics/skills`（--path なし、SKILL.md が20件）: 候補を列挙して終了コード2で止まることを確認した。

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
