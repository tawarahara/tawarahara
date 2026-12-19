# 「python -m kabu_reorder」で実行されたときの入口。
# 入力: コマンドライン引数。出力: cli.main の戻り値をプロセスの終了コードにする。
import sys

from .cli import main

sys.exit(main())
