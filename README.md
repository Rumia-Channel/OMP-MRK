# OMP-MRK — Native adaptive model routing

OMPを唯一のメインHarnessに維持するモデルルーティングキット。外部Harnessの追加やAPI認証情報の複製は不要。初期案は Gemini 4 Neon を司令塔、DeepSeek V4.1 Flash → Devin SWE-2.1 → GPT-6.2 Sol → GPT-6.2 Astra を実行階層とする。名称は論理的な役割であり、性能の実測順位ではない。

## 導入（初期実装・実機未検証）

```sh
git clone https://github.com/Rumia-Channel/OMP-MRK.git
cd OMP-MRK
node --test tests/engine.test.mjs
python3 install.py
python3 install.py --apply
```

既存のユーザー設定 `mrk/config.json` を保持し、MRK管理ファイルだけを更新する。Python 3.9+、Node 20+（テストのみ）。OMPのプロファイル等で場所が違う場合は `--agent-dir` を指定。起動後 `/mrk-models` で認証済みの正確なIDを確認し、`~/.omp/agent/mrk/config.json` の候補を置き換える。 `/mrk-status` で解決済みルートを表示する。例のIDは実環境で未確認。インストーラーは設定された完全なIDを委譲許可に追加するが、API認証や利用可能性は別途必要。Neonは通常の /model から選択する。MRKはモデルを勝手に切り替えない。

## 更新・診断・削除

OMPを終了してから、リポジトリのディレクトリで実行する。Windows PowerShellでも同じコマンド（python3 がない環境では python または py -3）を利用できる。

```sh
git pull
python3 install.py --apply
```

`--apply` は新規導入・既存更新を自動判別する。既存の `mrk/config.json` は一切上書きしない。旧版の同一ファイル（CRLFも許容）はそのまま引き継ぎ、`mrk/install-state.json` に管理対象のハッシュを記録する。以後は旧ハッシュとの照合で更新可能。未知のファイルや手編集済みの管理ファイルは通常停止し、内容を確認してから `--force --apply` を指定すればバックアップ付きで更新する。

| コマンド | 動作 |
| --- | --- |
| `python3 install.py` | 新規導入・更新のプレビュー |
| `python3 install.py --apply` | 導入または更新、OMP設定同期 |
| `python3 install.py --update --apply` | 既存導入のみ更新 |
| `python3 install.py --sync-models --apply` | OMPのモデル許可設定だけ再同期 |
| `python3 install.py --doctor` | ファイル、設定、OMP CLIの診断（書き込みなし） |
| `python3 install.py --uninstall` | 削除のプレビュー |
| `python3 install.py --uninstall --apply` | MRK管理コードと専用モデルロールを削除 |
| `python3 install.py --no-omp-config --apply` | OMP設定を変更せず導入・更新 |

更新・削除前の管理ファイルはエージェントディレクトリ直下の `mrk-files-backup-*` へ保存する。OMP設定は別途 `mrk-settings-backup-*` に退避。失敗時は変更したファイルと設定の復元を試みる。アンインストール後もユーザーの config.json、バックアップ、共有の OMP 設定（perCallModel、structured、allowlist）は残す。手動で変更したものや他の機能が利用している設定を消さないため。再インストール時は残した設定を再利用する。

診断は認証・モデル利用枠・実際の task 呼び出しを検証しない。実行時の確認は `/mrk-models` と `/mrk-status` で行う。

Pythonテスト: `python3 -m unittest discover -s tests -p "test_*.py"`。

## 設定

- `orchestrator`: 推奨司令塔（表示のみ、任意のメインモデルで動作）。
- `models`: 任意の役割名 → 正確な provider/model ID の候補配列。候補順に認証済みの最初の1つを採用。
- `routes`: 任意のルート名 → 役割の順序。役割の追加・改名・並べ替えは設定だけで可能。
- `disabledRoles`: 例えば ["lastResort"] で高価な最終段を無効化。
- `maxAttempts`: 1〜12。既定4。各モデルは1チェーンで最大1回。
- `enabled`: MRK全体のオン/オフ。
- `advisors.enabled`: 必要時に司令塔が相談する機能（既定 true）。
- `advisors.profiles`: 相談プロファイル → `models` の役割名。既定は `standard: lead`（SWE-2.1）、`extreme: lastResort`（Astra）。モデル候補は `models` から解決する。

初期ルート：routine は Flash→SWE→Sol→Astra、complex は SWE→Sol→Astra、hard は Sol→Astra。review は親と異なる系統を優先（実装者との独立性は親が別途確認）。SWEの常時中継は行わない。昇格はコードが実行し、親モデルへの再問い合わせを省く。複雑な実装をSWEから始める。SWEによるネストした管理は未実装。

## 戦略アドバイザー（実装とは独立）

Neon（または現在のメインモデル）が判断責任を持つ。通常の重要な設計・実装戦略については SWE-2.1 に相談し、最高難度の根本原因分析・独立した再検討には Astra を選択する。相談役は実装担当を管理しない。通常の小さな修正・進捗確認では呼ばない。通常相談が利用不能でも自動で Astra に切り替えない。相談結果を親が評価し、実装用ルートは別に選ぶ。

```js
import { consultAdvisor } from "/home/USER/.omp/agent/mrk/engine.mjs";
const advice = await consultAdvisor(tool, {
  profile: "standard", // exceptional problems: "extreme"
  question: "この設計の重大な欠陥と改善策は？",
  context: "要件・制約・既存案・観測結果を必要最小限で記述"
});
console.log(JSON.stringify(advice));
```

`mrk-advisor` は blocking / spawns: [] / tools: [] / advisor: false の専用エージェント。組込み調査・編集ツールを付与せず、構造化 yield で親だけに助言を返す。OMPのMCP・拡張・カスタムツールは別経路で追加され得るため、これは厳密なサンドボックスではない。外部ツールを一切持たせたくない場合は、該当セッションでそれらを無効にする。相談の回数制限（事前1回、重要な事情変化後1回）はプロンプト上の運用方針であり、強制的な利用枠制限ではない。最高難度の実装そのものを Astra に委譲する場合は `extreme` ルートも利用可能。従来の `routine` 昇格順は変更しない。

### 任意：OMPネイティブの継続監視 Advisor

必要時の相談に加えて、継続的にNeonをレビューさせる場合は、同梱の `examples/WATCHDOG.yml` を参考に既存のWATCHDOG設定へ手動で追加する。標準ではインストールしない。モデルIDを変更し、`/advisor configure` または `/advisor on` を利用する。SWE を通常監視、Astra を既定では無効とし、最高難度のセッションだけ手動で切り替える。両者を常時同時起動しない。OMPのネイティブ Advisor は主セッションのトランスクリプトを受信し、`tools: []` なら助言用の advise だけを持つ。必要時の相談とは別料金なので二重利用に注意。自動の難易度切替は MRK の consultAdvisor に限り、WATCHDOG 自体の切替は手動。

## OMP 側のモデル承認

MRKはOMPのネイティブな per-call model 選択と承認を使用する。`python3 install.py` は配置と設定変更をプレビューし、`--apply` で OMP 公式 `omp config set` により現在のグローバル設定に必要な変更を行う。手作業で YAML を編集する必要はない。

- `task.perCallModel: "on"` と `task.structured: true` を設定する。これらは OMP 全体に効く。
- 実行ルート・有効な相談役が参照するモデル候補の完全な ID を専用の `mrk_grant_<hash>` ロールとして追加する。他のロールを維持する。
- `task.perCallModelAllow` が明示設定されている場合は既存の項目を残して MRK の完全な ID を追加する。未設定なら設定を作らない（絞り込みなし）。これはモデル委譲の許可範囲を意図的に拡張する。API認証、ツール承認モード、停止中プロバイダーの解除は変更しない。
- 既存設定ファイルのバックアップを作り、書き込み結果を照合する。失敗時は変更したキーの復元を試みる。プロジェクト側の制限は上書きしない。
- `omp config path` によりアクティブなプロファイルを検出する。OMPを終了してから実行することを推奨。`--agent-dir` の指定が現在のプロファイルと違う場合は停止する。

モデルの変更後は `python3 install.py --sync-models` で確認し、`python3 install.py --sync-models --apply` で再同期する。以前の MRK 専用ロールは削除し、新しいものを追加する。以前の allowlist 項目は他の用途に影響させないため保持する（allowlist だけではモデルを許可できない）。MRKの設定だけインストールするには `--no-omp-config` を使う。新規導入時に例示IDを変更したい場合はリポジトリ内の `mrk/config.example.json` を先に編集する。

MRK専用Agentの `task.agentModelOverrides` に競合がある場合は停止する。JS eval、task、拡張機能は有効である必要がある。既存のプロジェクトや環境変数の制限で実行できない場合は `omp config get task.perCallModel` 等で確認する。

## 実行

通常の会話では、共通方針がメインモデルへ注入される。メインモデルが必要と判断した場合、OMPのJS eval内で以下を実行する（パスは実際の導入先に合わせる）。

```js
import { runAdaptive } from "/home/USER/.omp/agent/mrk/engine.mjs";
const result = await runAdaptive(tool, {
  route: "routine",
  task: "指定したバグを調査し、必要な修正を行う",
  acceptance: "関連する回帰テストが通り、無関係な変更がない"
});
console.log(JSON.stringify(result));
```

ネイティブtaskの blocking Agent と strict outputSchema を利用。構造化された status=retry なら次へ。complete でも証拠が空、未解決事項が残る場合は昇格。blocked、キャンセル、ネイティブエラー、未承認、未確定結果では停止し、親に検証を委ねる。前段の結果・変更ファイル・テスト結果・Agent IDを次段へ渡す。成功候補は candidate と表示され、親が実差分・テストを検証する。証拠自体の真正性を自動保証するものではない。共有作業ツリーを順番に利用するため、並行書き込みや失敗時の自動ロールバックは行わない。別タスクでの自動並列化は未実装。

## 制限と検証

この初期PRは純粋ルーティングエンジンのテストを含む。実OMPでの拡張ロード、eval→task、権限、Agent Hubの表示、各Providerの応答・料金・クォータ、構造化yield対応の統合試験は必要。認証済み一覧はクォータ残量を保証しない。ネイティブ障害を分類して自動切替する処理は安全のため未実装。明示的な技術的未解決のみ昇格。機密データを別Providerに送る場合はユーザーの許可を確認する。

参考: [OMP extensions](https://github.com/can1357/oh-my-pi/blob/main/docs/extensions.md), [task](https://github.com/can1357/oh-my-pi/blob/main/docs/tools/task.md), [eval](https://github.com/can1357/oh-my-pi/blob/main/docs/tools/eval.md), [settings](https://github.com/can1357/oh-my-pi/blob/main/docs/settings.md).
