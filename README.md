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

既存ファイルを上書きしない。Python 3.9+、Node 20+（テストのみ）。OMPのプロファイル等で場所が違う場合は `--agent-dir` を指定。起動後 `/mrk-models` で認証済みの正確なIDを確認し、`~/.omp/agent/mrk/config.json` の候補を置き換える。 `/mrk-status` で解決済みルートを表示する。例のIDは実環境で未確認であり自動承認されない。Neonは通常の /model から選択する。MRKはモデルを勝手に切り替えない。

## 設定

- `orchestrator`: 推奨司令塔（表示のみ、任意のメインモデルで動作）。
- `models`: 任意の役割名 → 正確な provider/model ID の候補配列。候補順に認証済みの最初の1つを採用。
- `routes`: 任意のルート名 → 役割の順序。役割の追加・改名・並べ替えは設定だけで可能。
- `disabledRoles`: 例えば ["lastResort"] で高価な最終段を無効化。
- `maxAttempts`: 1〜12。既定4。各モデルは1チェーンで最大1回。
- `enabled`: MRK全体のオン/オフ。

初期ルート：routine は Flash→SWE→Sol→Astra、complex は SWE→Sol→Astra、hard は Sol→Astra。review は親と異なる系統を優先（実装者との独立性は親が別途確認）。SWEの常時中継は行わない。昇格はコードが実行し、親モデルへの再問い合わせを省く。複雑な実装をSWEから始める。SWEによるネストした管理は未実装。

## OMP 側のモデル承認

MRKはOMPのネイティブな per-call model 選択と承認を使用する。ユーザーのグローバル `config.yml` の既存内容に `task.perCallModel: "on"` と、実際に使うモデルの `modelRoles` 割当を追加する（既存のマップを置き換えないこと）。必要に応じ `task.perCallModelAllow` を調整し、MRK専用Agentに `task.agentModelOverrides` を設定しない。未承認モデルは実行されず、拒否時は停止する。 `omp config list` でインストール版の仕様を確認。JS eval、task、拡張機能が有効であること。自動承認や承認モードの変更は不要。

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
