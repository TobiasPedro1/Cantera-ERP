import streamlit as st


def apply_global_styles() -> None:
    """Apply the visual foundation without changing Streamlit behavior."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

        :root {
            --cantera-ink: #1c2733;
            --cantera-muted: #637080;
            --cantera-border: #dce2e8;
            --cantera-brand: #176b87;
            --cantera-brand-dark: #0f536b;
            --cantera-panel: #ffffff;
            --cantera-canvas: #f4f6f8;
            --cantera-success: #287a52;
            --cantera-warning: #b8660b;
            --cantera-danger: #b53a3a;
        }

        html, body, [class*="css"] {
            font-family: "Inter", sans-serif;
        }

        .stApp {
            background: var(--cantera-canvas);
        }

        [data-testid="stHeader"] {
            background: color-mix(in srgb, var(--cantera-canvas) 90%, transparent);
        }

        [data-testid="stSidebar"] {
            background: #17212b;
            border-right: 1px solid #243240;
        }

        [data-testid="stSidebar"] * {
            color: #e8edf2;
        }

        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
        [data-testid="stSidebar"] .stCaption {
            color: #aeb9c5;
        }

        [data-testid="stSidebar"] [data-testid="stButton"] button {
            background: #202d3a;
            border-color: #344454;
            color: #f7f9fb;
        }

        [data-testid="stSidebarNav"] a {
            border-radius: 8px;
            margin: 2px 8px;
        }

        [data-testid="stSidebarNav"] a[aria-current="page"] {
            background: #243847;
        }

        .block-container {
            max-width: 1440px;
            padding-top: 2rem;
            padding-bottom: 4rem;
        }

        h1, h2, h3 {
            color: var(--cantera-ink);
            letter-spacing: -0.025em;
        }

        h1 {
            font-size: 1.9rem !important;
            font-weight: 700 !important;
        }

        h2 {
            font-size: 1.2rem !important;
            font-weight: 650 !important;
        }

        [data-testid="stMetric"],
        [data-testid="stVerticalBlockBorderWrapper"] {
            background: var(--cantera-panel);
            border-color: var(--cantera-border);
            box-shadow: 0 1px 2px rgba(23, 33, 43, 0.035);
        }

        [data-testid="stMetric"] {
            min-height: 132px;
            padding: 1.1rem 1.2rem;
            border: 1px solid var(--cantera-border);
            border-radius: 10px;
        }

        [data-testid="stMetricLabel"] {
            color: var(--cantera-muted);
            font-weight: 500;
        }

        [data-testid="stMetricValue"] {
            color: var(--cantera-ink);
            font-size: 1.65rem;
            font-variant-numeric: tabular-nums;
        }

        [data-testid="stDataFrame"] {
            border: 1px solid var(--cantera-border);
            border-radius: 10px;
            overflow: hidden;
        }

        .cantera-brand {
            padding: 0.65rem 0.65rem 1.1rem;
            margin-bottom: 0.5rem;
            border-bottom: 1px solid #2c3946;
        }

        .cantera-brand__name {
            color: #ffffff;
            font-size: 1.18rem;
            font-weight: 700;
            letter-spacing: -0.02em;
        }

        .cantera-brand__tagline {
            color: #93a1ae;
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0.08em;
            margin-top: 0.2rem;
            text-transform: uppercase;
        }

        .cantera-kicker {
            color: var(--cantera-brand);
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            margin-bottom: 0.35rem;
            text-transform: uppercase;
        }

        .cantera-page-title {
            color: var(--cantera-ink);
            font-size: clamp(1.65rem, 3vw, 2rem);
            font-weight: 700;
            letter-spacing: -0.035em;
            line-height: 1.15;
            margin: 0;
        }

        .cantera-page-description {
            color: var(--cantera-muted);
            font-size: 0.94rem;
            line-height: 1.55;
            margin: 0.55rem 0 1.5rem;
            max-width: 760px;
        }

        .cantera-section-label {
            color: var(--cantera-muted);
            font-size: 0.73rem;
            font-weight: 700;
            letter-spacing: 0.07em;
            margin: 0 0 0.7rem;
            text-transform: uppercase;
        }

        .cantera-empty {
            align-items: center;
            background: #ffffff;
            border: 1px dashed #cbd4dc;
            border-radius: 10px;
            display: flex;
            flex-direction: column;
            justify-content: center;
            min-height: 230px;
            padding: 2rem;
            text-align: center;
        }

        .cantera-empty__eyebrow {
            color: var(--cantera-brand);
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
        }

        .cantera-empty__title {
            color: var(--cantera-ink);
            font-size: 1.05rem;
            font-weight: 650;
            margin-top: 0.45rem;
        }

        .cantera-empty__body {
            color: var(--cantera-muted);
            font-size: 0.87rem;
            line-height: 1.55;
            margin-top: 0.45rem;
            max-width: 520px;
        }

        .cantera-status {
            align-items: center;
            background: #edf6f8;
            border: 1px solid #cde3e8;
            border-radius: 999px;
            color: var(--cantera-brand-dark);
            display: inline-flex;
            font-size: 0.72rem;
            font-weight: 650;
            padding: 0.26rem 0.6rem;
        }

        .cantera-login {
            margin: 8vh auto 0;
            max-width: 480px;
            text-align: center;
        }

        .cantera-login__mark {
            align-items: center;
            background: #17212b;
            border-radius: 12px;
            color: #ffffff;
            display: inline-flex;
            font-size: 1.1rem;
            font-weight: 700;
            height: 48px;
            justify-content: center;
            margin-bottom: 1.4rem;
            width: 48px;
        }

        .cantera-login h1 {
            margin-bottom: 0.65rem;
        }

        .cantera-login p {
            color: var(--cantera-muted);
            line-height: 1.6;
            margin: 0 auto 1.5rem;
        }

        @media (max-width: 768px) {
            .block-container {
                padding-left: 1rem;
                padding-right: 1rem;
                padding-top: 1.25rem;
            }
            [data-testid="stMetric"] {
                min-height: 112px;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
