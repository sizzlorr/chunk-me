"""Unit tests for DocumentStructureAnalyzer feature extraction and heuristic fallback."""

from chunk_me.schemas.chunking import (
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation
from chunk_me.services.analyzer import DocumentStructureAnalyzer, calibrate_recommendation


def test_analyzer_extracts_headers_ignores_fenced_comments_and_counts_tables() -> None:
    """Analyzer counts true ATX headers, ignores code-fence comments, and extracts excerpts."""
    md = (
        "# Architecture\n"
        "Introductory paragraph explaining the system.\n\n"
        "## Retrieval\n"
        "- Dense vector lookup\n"
        "- Sparse BM25 FTS\n\n"
        "| Mode | Speed |\n"
        "| :--- | :--- |\n"
        "| Fast | 12ms |\n\n"
        "### Implementation\n"
        "```python\n"
        "# This Python comment must NOT count as a Markdown header\n"
        "def run() -> None:\n"
        "    pass\n"
        "```\n"
    )
    analyzer = DocumentStructureAnalyzer()
    features = analyzer.analyze(
        raw_text=md,
        filename="arch.md",
        content_type="text/markdown",
        page_count=1,
    )

    assert features.detected_format == "markdown"
    assert features.header_count == 3
    assert features.max_header_depth == 3
    assert features.code_block_count == 1
    assert features.code_ratio > 0.0
    assert features.table_line_count == 3
    assert features.list_item_count == 2
    assert features.token_count > 0
    assert len(features.sample_excerpts) >= 1
    assert all(len(ex) <= 300 for ex in features.sample_excerpts)


def test_analyzer_heuristic_selects_strategy_by_structure() -> None:
    """Heuristic fallback picks markdown for header-rich, parent_child for long, else recursive."""
    analyzer = DocumentStructureAnalyzer()

    md_features = DocumentFeatures(
        char_count=3000,
        word_count=500,
        token_count=700,
        page_count=1,
        paragraph_count=10,
        avg_paragraph_tokens=60.0,
        header_count=6,
        header_density_per_1k_tokens=8.5,
        max_header_depth=3,
        code_block_count=1,
        code_ratio=0.1,
        table_line_count=0,
        table_ratio=0.0,
        list_item_count=4,
        detected_format="markdown",
        sample_excerpts=["# Architecture"],
    )
    md_rec = analyzer.recommend_heuristic(md_features)
    assert isinstance(md_rec.recommended_config, MarkdownConfig)
    assert md_rec.used_fallback is True

    long_pdf = md_features.model_copy(
        update={
            "token_count": 4000,
            "page_count": 8,
            "header_count": 0,
            "header_density_per_1k_tokens": 0.0,
            "detected_format": "pdf",
        }
    )
    pc_rec = analyzer.recommend_heuristic(long_pdf)
    assert isinstance(pc_rec.recommended_config, ParentChildConfig)
    assert pc_rec.used_fallback is True

    short_txt = md_features.model_copy(
        update={
            "token_count": 350,
            "page_count": 1,
            "header_count": 0,
            "header_density_per_1k_tokens": 0.0,
            "detected_format": "text",
        }
    )
    rec_rec = analyzer.recommend_heuristic(short_txt)
    assert isinstance(rec_rec.recommended_config, RecursiveConfig)
    assert rec_rec.used_fallback is True


def test_analyzer_detects_pdf_bold_subheadings_and_recommends_semantic() -> None:
    """PDF resumes with bold sub-headings or coarse ATX sections route to semantic, not markdown."""
    analyzer = DocumentStructureAnalyzer()

    pdf_resume = (
        "## Summary\n"
        "Senior full-stack engineer with 10+ years of experience.\n\n"
        "## Commercial Work Experience\n"
        "**Trinetix - Full-Stack Software Engineer**\n"
        "Architected Python FastAPI microservices and React dashboards across deployments.\n\n"
        "**Earlier Experience (Hotelfriend, STUDY.UA)**\n"
        "Led booking engine modernization, payment gateways, and distributed SQL reporting.\n\n"
        "**Acme Corp - Backend Engineer**\n"
        "Built event-driven ETL workers and search indexes.\n\n"
        "## Skills\n"
        "Python, TypeScript, PostgreSQL, LangGraph.\n"
    )
    resume_features = analyzer.analyze(
        raw_text=pdf_resume,
        filename="Ihor_CV.pdf",
        content_type="application/pdf",
        page_count=2,
    )
    assert resume_features.detected_format == "pdf"
    assert resume_features.bold_subheading_count >= 3
    assert resume_features.max_section_tokens > 0

    resume_rec = analyzer.recommend_heuristic(resume_features)
    assert isinstance(resume_rec.recommended_config, SemanticConfig)
    assert resume_rec.used_fallback is True

    balanced_pdf = (
        "## Section One\n"
        "Concise overview paragraph for section one.\n\n"
        "## Section Two\n"
        "Concise overview paragraph for section two.\n\n"
        "## Section Three\n"
        "Concise overview paragraph for section three.\n"
    )
    balanced_pdf_features = analyzer.analyze(
        raw_text=balanced_pdf,
        filename="clean_spec.pdf",
        content_type="application/pdf",
        page_count=1,
    )
    assert balanced_pdf_features.bold_subheading_count == 0
    assert balanced_pdf_features.max_section_tokens <= 800
    assert isinstance(
        analyzer.recommend_heuristic(balanced_pdf_features).recommended_config,
        MarkdownConfig,
    )


def test_analyzer_samples_five_zones_and_detects_unfenced_pdf_code() -> None:
    """Analyzer samples 5 zones + hotspot and detects unfenced Python/PIO listings cleanly."""
    analyzer = DocumentStructureAnalyzer()

    early_prose = "\n\n".join(
        [
            "## Chapter 1: Getting Started\n"
            "The Raspberry Pi Pico runs MicroPython on dual Cortex-M0+ cores with RP2040 GPIO.",
            "- Bullet list item one should never count as code()",
            "> Blockquote callout with 0xFF register mention should never count as code.",
            "| Pin | Function | Voltage |\n| :--- | :--- | :--- |\n| GP0 | UART0 TX | 3.3V |",
        ]
        * 3
    )
    mid_prose = "\n\n".join(
        [
            "### Pin Configuration Details\n"
            "Configure pull-ups carefully and review datasheet limits before connecting SPI LCDs."
        ]
        * 4
    )
    late_code = (
        "### Appendix A: neopixel_ring.py and PIO State Machine\n"
        "@rp2.asm_pio(sideset_init=rp2.PIO.OUT_LOW, out_shiftdir=rp2.PIO.SHIFT_LEFT)\n"
        "def ws2812():\n"
        "    pull()\n"
        "    out(x, 32)\n"
        "    jmp(not_x, 'do_zero')\n"
        "    wrap_target()\n"
        "    nop()\n"
        "    wrap()\n\n"
        "### Appendix B: sh1106.py Driver\n"
        "class SH1106_I2C:\n"
        "    def __init__(self, width, height, i2c, addr=0x3C):\n"
        "        self.width = width\n"
        "        self.height = height\n"
        "        self.i2c = i2c\n"
        "        self.addr = addr\n"
        "    def write_cmd(self, cmd):\n"
        "        buf = bytearray([0x80, cmd])\n"
        "        self.i2c.writeto(self.addr, buf)\n"
    )
    full_doc = f"{early_prose}\n\n{mid_prose}\n\n{late_code}\n\nClosing notes."

    features = analyzer.analyze(
        raw_text=full_doc,
        filename="RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf",
        content_type="application/pdf",
        page_count=54,
    )

    assert {"10%", "50%", "90%", "code_hotspot"}.issubset(set(features.sample_zones))
    assert len(features.sample_excerpts) == len(features.sample_zones)
    assert features.code_block_count >= 2
    assert features.max_code_block_tokens > 0
    assert features.late_code_ratio > features.code_ratio
    assert features.paragraph_token_p95 >= features.avg_paragraph_tokens
    assert features.has_mixed_code_and_prose is True

    # Pure lists/blockquotes/tables alone must NOT trigger unfenced code detection.
    non_code = (
        "# Hardware Notes\n"
        "- Install `uf2` firmware()\n"
        "* Check `pin = 15` on board\n"
        "> Ensure GND = 0V before power-on;\n\n"
        "| Register | Hex |\n| :--- | :--- |\n| CTRL | 0x04 |\n"
    )
    non_code_features = analyzer.analyze(
        raw_text=non_code,
        filename="notes.md",
        content_type="text/markdown",
        page_count=1,
    )
    assert non_code_features.code_block_count == 0
    assert non_code_features.code_ratio == 0.0


def test_analyzer_heuristic_rebalances_large_technical_pdf_and_calibrates_confidence() -> None:
    """54-page code-heavy technical PDF routes to Parent-Child with contextual_prefix & warnings."""
    analyzer = DocumentStructureAnalyzer()
    tech_pdf = DocumentFeatures(
        char_count=90_000,
        word_count=14_000,
        token_count=18_500,
        page_count=54,
        paragraph_count=220,
        avg_paragraph_tokens=80.0,
        paragraph_token_p95=190.0,
        header_count=28,
        header_density_per_1k_tokens=1.5,
        max_header_depth=3,
        code_block_count=14,
        code_ratio=0.18,
        late_code_ratio=0.20,
        max_code_block_tokens=620,
        has_mixed_code_and_prose=True,
        table_line_count=45,
        table_ratio=0.04,
        list_item_count=60,
        bold_subheading_count=12,
        max_section_tokens=2400,
        detected_format="pdf",
        sample_zones=["10%", "30%", "50%", "70%", "90%", "code_hotspot"],
        sample_excerpts=["Chapter 1", "Mid", "Code"],
    )

    rec = analyzer.recommend_heuristic(tech_pdf)
    assert isinstance(rec.recommended_config, ParentChildConfig)
    assert rec.recommended_config.parent_overlap > 0
    assert rec.recommended_config.contextual_prefix is True
    assert rec.confidence_tier == "medium"
    assert rec.confidence <= 0.79
    assert rec.calibration_factors
    assert any("OpenRouter" in warning for warning in rec.risk_warnings)
    assert isinstance(rec.alternative_config, RecursiveConfig)
    assert rec.alternative_config.contextual_prefix is True


def test_analyzer_detects_flattened_and_numbered_pdf_code_listings() -> None:
    """Flattened, line-numbered, and <br>-delimited PDF code listings count toward code_ratio."""
    analyzer = DocumentStructureAnalyzer()

    pdf_text = (
        "## 3.1. Blinking an LED\n"
        "In Chapter 2 we saw how the machine.Pin class could be used to turn an LED on and off "
        "by driving a GPIO pin high and low. The hardware timer class triggers callbacks at "
        "regular intervals without blocking your main loop.\n\n"
        '1 from machine import Pin, Timer 2 3 led = Pin("LED", Pin.OUT) 4 tim = Timer() '
        "5 def tick(timer): 6     global led 7     led.toggle() 8 "
        "9 tim.init(freq=2.5, mode=Timer.PERIODIC, callback=tick)\n\n"
        "## 3.2. I2C Bus\n"
        "- 1 from machine import I2C 2 3 i2c = I2C(0) _# defaults to GP8/GP9_\n\n"
        "## 3.3. Interrupts & REPL\n"
        "1 from machine import Pin<br>2<br>3 p2 = Pin(2, Pin.IN, Pin.PULL_UP)<br>"
        '4 p2.irq(lambda pin: print("IRQ"), Pin.IRQ_FALLING)<br><!-- End of picture text -->\n\n'
        ">>> print('Hello Pico!')<br>Hello Pico!<br>>>><br><!-- End of picture text -->\n\n"
        "## Appendix A: SH1106 Driver\n"
        "25 _# THE SOFTWARE._ 26 _#_ 27 _# Sample code sections_ 28 _# SPI Pin Map_\n\n"
        "89     def __init__(self, width, height, external_vcc): "
        "90         self.width = width 91         self.height = height "
        "92         self.external_vcc = external_vcc\n\n"
        "Install tools:\n"
        "$ sudo apt update $ sudo apt install cmake gcc-arm-none-eabi\n"
    )

    features = analyzer.analyze(
        raw_text=pdf_text,
        filename="RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf",
        content_type="application/pdf",
        page_count=54,
    )

    assert features.code_ratio >= 0.25
    assert features.code_block_count >= 5
    assert features.max_code_block_tokens > 0
    assert features.has_mixed_code_and_prose is True
    assert "code_hotspot" in features.sample_zones


def test_analyzer_detects_repl_shell_backtick_and_unnumbered_multi_statements() -> None:
    """REPL prompts, shell commands, backtick lines, and multi-statement code lines count."""
    analyzer = DocumentStructureAnalyzer()

    text = (
        "# Quickstart\n"
        "Follow these steps to clone the repository:\n\n"
        "$ git clone https://github.com/micropython/micropython.git --branch master\n\n"
        "Then test the board in the MicroPython REPL:\n\n"
        '>>> from machine import Pin >>> led = Pin("LED", Pin.OUT) >>> led.value(1)\n\n'
        "Read the internal and external ADC inputs:\n\n"
        "adc = machine.ADC(4) _# internal temp_ adc = machine.ADC(0) _# channel 0_\n\n"
        "Or compile a small C helper:\n\n"
        '`int main() { int x = 1; printf("%d", x); return 0; }`\n\n'
        "Full numbered listing:\n\n"
        "1 import time\n"
        "2 import rp2\n"
        "3 from machine import Pin\n"
    )

    features = analyzer.analyze(
        raw_text=text,
        filename="quickstart.pdf",
        content_type="application/pdf",
        page_count=2,
    )

    assert features.code_block_count == 5
    assert features.code_ratio >= 0.35
    assert features.max_code_block_tokens > 0


def test_analyzer_avoids_false_positives_on_prose_lists_tables_and_single_lines() -> None:
    """Numbered lists, TOC pipe tables with <br>, inline numbers, currency, and prose stay 0%."""
    analyzer = DocumentStructureAnalyzer()

    prose = (
        "# Overview\n\n"
        "| Section | Page |\n"
        "| :--- | ---: |\n"
        "|<br>1. Overview . . . . . . . . . . . . . . . . . . . . . . . 4|\n"
        "|2. Getting Started . . . . . . . . . . . . . . . . . . . . . 8<br>|\n\n"
        "In 1 section we discuss 2 topics and 3 methods for embedded systems.\n"
        "Axis ticks: 1 2 3 4 5\n\n"
        "1. First numbered list item.\n"
        "2. Second numbered list item.\n"
        "3. Third numbered list item.\n\n"
        "The budget was $ 100 or $50 depending on the hardware kit.\n"
        "Refer to the machine.Pin documentation for pinout details.\n\n"
        "led = Pin(25, Pin.OUT)\n\n"
        "Final concluding paragraph with no code listings at all.\n"
    )

    features = analyzer.analyze(
        raw_text=prose,
        filename="guide.pdf",
        content_type="application/pdf",
        page_count=1,
    )

    assert features.code_block_count == 0
    assert features.code_ratio == 0.0
    assert features.max_code_block_tokens == 0
    assert features.late_code_ratio == 0.0
    assert features.dot_leader_line_count == 2
    assert features.dot_leader_char_ratio > 0.0


def test_analyzer_recommends_m14_flags_when_thresholds_trigger() -> None:
    """Profiler heuristic enables strip_headers_footers, normalize_dot_leaders, and key_value."""
    analyzer = DocumentStructureAnalyzer()
    table_lines = "\n".join(f"Row {i} . . . . . . . . . . . {i}.0" for i in range(18))
    md_table = "\n".join(
        ["| ColA | ColB |", "| :--- | :--- |", *[f"| A{i} | B{i} |" for i in range(26)]]
    )
    text = f"# Report\n\n{table_lines}\n\n{md_table}\n"

    features = analyzer.analyze(
        raw_text=text,
        filename="bls.pdf",
        content_type="application/pdf",
        page_count=10,
        header_footer_blocks_stripped=10,
        header_footer_samples=["BLS Report Header"],
    )
    assert features.header_footer_blocks_stripped == 10
    assert features.header_footer_samples == ["BLS Report Header"]
    assert features.dot_leader_line_count == 18
    assert features.dot_leader_char_ratio >= 0.05

    rec = analyzer.recommend_heuristic(features)
    assert rec.recommended_config.strip_headers_footers is True
    assert rec.recommended_config.normalize_dot_leaders is True
    assert rec.recommended_config.table_format == "key_value"
    assert "strip_headers_footers" in rec.reasoning
    assert "normalize_dot_leaders" in rec.reasoning
    assert "Key-Value" in rec.reasoning

    # Clean prose document keeps all M14 opt-in flags disabled.
    clean_features = analyzer.analyze(
        raw_text="Simple prose paragraph.\n\nAnother clean prose paragraph.",
        filename="clean.txt",
        content_type="text/plain",
        page_count=1,
    )
    clean_rec = analyzer.recommend_heuristic(clean_features)
    assert clean_rec.recommended_config.strip_headers_footers is False
    assert clean_rec.recommended_config.normalize_dot_leaders is False
    assert clean_rec.recommended_config.table_format == "markdown"


def test_calibrate_recommendation_clamps_unsupported_strip_headers_footers() -> None:
    """calibrate_recommendation resets strip_headers_footers when zero margin blocks stripped."""
    analyzer = DocumentStructureAnalyzer()
    clean_features = analyzer.analyze(
        raw_text="Simple prose paragraph.\n\nAnother clean prose paragraph.",
        filename="clean.pdf",
        content_type="application/pdf",
        page_count=2,
        header_footer_blocks_stripped=0,
    )
    raw_rec = ProfilerRecommendation(
        recommended_config=RecursiveConfig(strip_headers_footers=True),
        alternative_config=ParentChildConfig(strip_headers_footers=True),
        reasoning="LLM mistakenly enabled header stripping.",
        confidence=0.82,
        confidence_tier="high",
        used_fallback=False,
    )

    calibrated = calibrate_recommendation(raw_rec, clean_features)
    assert calibrated.recommended_config.strip_headers_footers is False
    assert calibrated.alternative_config is not None
    assert calibrated.alternative_config.strip_headers_footers is False


def test_calibrate_recommendation_enables_or_clamps_include_figures() -> None:
    """calibrate_recommendation enables include_figures on captioned diagrams and clamps when 0."""
    analyzer = DocumentStructureAnalyzer()
    with_fig = analyzer.analyze(
        raw_text="See Figure 1 for power rails.",
        filename="schematic.pdf",
        content_type="application/pdf",
        page_count=3,
        figure_count=1,
        figure_samples=["Figure 1: Power rail schematic"],
    )
    rec = calibrate_recommendation(
        ProfilerRecommendation(
            recommended_config=RecursiveConfig(include_figures=False),
            reasoning="Standard technical PDF.",
            confidence=0.80,
            confidence_tier="high",
            used_fallback=False,
        ),
        with_fig,
    )
    assert rec.recommended_config.include_figures is True
    assert any("Vision AI quota" in w or "multimodal API quota" in w for w in rec.risk_warnings)

    no_fig = analyzer.analyze(
        raw_text="Pure prose document.",
        filename="notes.pdf",
        content_type="application/pdf",
        page_count=1,
        figure_count=0,
    )
    clamped = calibrate_recommendation(
        ProfilerRecommendation(
            recommended_config=RecursiveConfig(include_figures=True),
            alternative_config=ParentChildConfig(include_figures=True),
            reasoning="LLM wrongly turned figures on.",
            confidence=0.80,
            confidence_tier="high",
            used_fallback=False,
        ),
        no_fig,
    )
    assert clamped.recommended_config.include_figures is False
    assert clamped.alternative_config is not None
    assert clamped.alternative_config.include_figures is False
