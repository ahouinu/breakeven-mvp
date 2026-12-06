"""`cost-pipeline browse`: a small Textual view over one precomputed `PipelineResult`.

The result already holds every ordered pair, so changing the baseline only filters
`result.pairs`. Nothing is recomputed.
"""

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Footer, Header, Static

from cost_pipeline.analysis.aggregate import PipelineResult
from cost_pipeline.analysis.compare import BANDS
from cost_pipeline.report import (
    UNPRICED,
    break_even_for,
    extra_success_cost,
    pct,
    pp,
    signed_usd,
    usd,
)
from cost_pipeline.rich_report import plain, verdict_text


class BrowseApp(App[None]):
    TITLE = "cost-pipeline"
    SUB_TITLE = "select a config to make it the baseline"
    BINDINGS = [Binding("q", "quit", "Quit")]  # noqa: RUF012 (Textual's declared type)
    CSS = """
    #configs { height: 1fr; }
    #pairs { height: 1fr; }
    #pairs-title { padding: 1 1 0 1; text-style: bold; }
    """

    def __init__(self, result: PipelineResult) -> None:
        super().__init__()
        self.result = result
        self.baseline = next(iter(result.baselines.values()), result.configs[0].label)

    def compose(self) -> ComposeResult:
        yield Header()
        yield DataTable(id="configs", cursor_type="row", zebra_stripes=True)
        yield Static(id="pairs-title")
        yield DataTable(id="pairs", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        configs = self.query_one("#configs", DataTable)
        configs.add_columns("config", "tasks", "trials", "pass", "cost/task", "cost/success")
        configs.add_column("price")
        for c in self.result.configs:
            configs.add_row(
                *plain(
                    c.label,
                    str(c.tasks),
                    str(c.trials),
                    pct(c.pass_rate),
                    usd(c.cost_per_task),
                    usd(c.cost_per_success),
                    UNPRICED if not c.priced else str(c.basis),
                ),
                key=c.label,
            )
        pairs = self.query_one("#pairs", DataTable)
        pairs.add_columns("candidate", "Δpass", "95% CI", "Δcost/task", "$/extra success")
        pairs.add_columns(*(f"BE {name} ${rate}/h" for name, rate in BANDS.items()), "verdict")
        self.show_pairs()
        configs.focus()

    def show_pairs(self) -> None:
        pairs = [p for p in self.result.pairs if p.baseline == self.baseline]
        title = f"Pairs against baseline {self.baseline}"
        if not pairs:
            title += ": none (unpriced, or no priced candidate shares its tasks)"
        self.query_one("#pairs-title", Static).update(Text(title))
        table = self.query_one("#pairs", DataTable)
        table.clear()
        for p in pairs:
            table.add_row(
                *plain(
                    p.candidate,
                    pp(p.delta_pass),
                    f"[{pp(p.ci_low)}, {pp(p.ci_high)}]",
                    signed_usd(p.delta_cost),
                    extra_success_cost(p),
                    *(break_even_for(p, band) for band in BANDS),
                    verdict_text(p.verdict),
                ),
                key=p.candidate,
            )

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "configs" and event.row_key.value is not None:
            self.baseline = event.row_key.value
            self.show_pairs()
