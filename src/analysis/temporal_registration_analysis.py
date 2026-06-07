import marimo

__generated_with = "0.23.8"
app = marimo.App(width="full")


@app.cell
def _():
    import sqlite3
    import pandas as pd
    import numpy as np
    import matplotlib.pyplot as plt
    import seaborn as sns
    import marimo as mo
    from pathlib import Path
    from datetime import datetime

    return (
        Path,
        datetime,
        mo,
        np,
        pd,
        plt,
        sns,
        sqlite3,
    )


@app.cell
def _(Path, datetime, pd, sqlite3):
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()

    db_path = _root / "data/cache/voyager_cache.sqlite"
    if not db_path.exists():
        df_reg = pd.DataFrame()
        db_error = f"Database not found at {db_path}. Please run database initialization first."
    else:
        db_error = None
        conn = sqlite3.connect(str(db_path))
        reg_query = """
            SELECT 
                tr.frame_n_id,
                tr.frame_n_plus_1_id,
                tr.objective_name,
                tr.dx,
                tr.dy,
                tr.score,
                tr.second_best_score,
                tr.score_gap,
                tr.is_best_on_search_boundary,
                m_n.start_time AS start_time_n
            FROM temporal_registration tr
            LEFT JOIN image_metadata m_n ON tr.frame_n_id = m_n.img_member
        """
        try:
            df_reg = pd.read_sql_query(reg_query, conn)
        except Exception as e:
            df_reg = pd.DataFrame()
            db_error = f"Error reading temporal_registration table: {e}"
        conn.close()

        def parse_date(d_str):
            if not isinstance(d_str, str):
                return pd.NaT
            if d_str.endswith('Z'):
                d_str = d_str[:-1] + '+00:00'
            try:
                return datetime.fromisoformat(d_str)
            except:
                return pd.NaT

        if not df_reg.empty:
            df_reg['date'] = df_reg['start_time_n'].apply(parse_date)
            df_reg = df_reg.sort_values('date').reset_index(drop=True)
            # Add a numeric frame index based on unique pairs chronologically
            unique_pairs = df_reg[['start_time_n', 'date']].drop_duplicates().sort_values('date').reset_index(drop=True)
            unique_pairs['pair_index'] = unique_pairs.index
            df_reg = df_reg.merge(unique_pairs[['start_time_n', 'pair_index']], on='start_time_n', how='left')
        else:
            df_reg = pd.DataFrame(columns=[
                'frame_n_id', 'frame_n_plus_1_id', 'objective_name', 
                'dx', 'dy', 'score', 'second_best_score', 'score_gap', 
                'is_best_on_search_boundary', 'start_time_n', 'date', 'pair_index'
            ])

    return db_error, df_reg


@app.cell
def _(db_error, mo):
    if db_error:
        _out = mo.md(f"### ❌ Error Loading Data\n{db_error}")
    else:
        _out = mo.md("""
        # ⏱️ Voyager Temporal Registration Analysis Dashboard
        This notebook visualizes and analyzes consecutive frame-pair alignment offsets $(dx, dy)$ estimated across different objective functions.
        """)
    _out
    return


@app.cell
def _(df_reg, mo, plt):
    if df_reg.empty:
        _out = mo.md("No temporal registration data available.")
    else:
        _fig, (_ax1, _ax2) = plt.subplots(2, 1, figsize=(14, 10), sharex=True)

        objectives = df_reg['objective_name'].unique()
        colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd']

        for i, obj in enumerate(objectives):
            subset = df_reg[df_reg['objective_name'] == obj].sort_values('pair_index')
            _ax1.plot(subset['pair_index'], subset['dx'], label=obj, color=colors[i % len(colors)], alpha=0.6)
            _ax2.plot(subset['pair_index'], subset['dy'], label=obj, color=colors[i % len(colors)], alpha=0.6)

        _ax1.set_ylabel("dx Offset (px)")
        _ax1.set_title("X Translation Offsets (dx) by Objective Function")
        _ax1.legend(loc="upper left")
        _ax1.grid(True, alpha=0.3)

        _ax2.set_ylabel("dy Offset (px)")
        _ax2.set_xlabel("Consecutive Frame Pair Index")
        _ax2.set_title("Y Translation Offsets (dy) by Objective Function")
        _ax2.legend(loc="upper left")
        _ax2.grid(True, alpha=0.3)

        plt.tight_layout()
        _out = mo.vstack([
            mo.md("---"),
            mo.md("### 📊 Alignment Offsets Trajectories"),
            mo.md("Visualizes translation offsets ($dx$, $dy$) over the sequence of image pairs."),
            mo.as_html(_fig)
        ])
        plt.close()
    _out
    return


@app.cell
def _(df_reg, mo, plt):
    if df_reg.empty or len(df_reg['objective_name'].unique()) <= 1:
        _out = mo.md("")
    else:
        # Pivot offsets to compute std dev across objectives per pair_index
        pivot_dx = df_reg.pivot(index='pair_index', columns='objective_name', values='dx')
        pivot_dy = df_reg.pivot(index='pair_index', columns='objective_name', values='dy')

        dx_std = pivot_dx.std(axis=1)
        dy_std = pivot_dy.std(axis=1)

        _fig, _ax = plt.subplots(figsize=(14, 5))
        _ax.plot(dx_std.index, dx_std.values, label="Std(dx) between objectives", color='#d62728', alpha=0.7)
        _ax.plot(dy_std.index, dy_std.values, label="Std(dy) between objectives", color='#e377c2', alpha=0.7)
        _ax.set_ylabel("Standard Deviation of Offsets (px)")
        _ax.set_xlabel("Consecutive Frame Pair Index")
        _ax.set_title("Objective Function Disagreement (Spread of dx/dy Offsets)")
        _ax.legend(loc="upper left")
        _ax.grid(True, alpha=0.3)

        plt.tight_layout()
        _out = mo.vstack([
            mo.md("---"),
            mo.md("### 🎯 Objective Disagreement / Uncertainty"),
            mo.md("High standard deviation indicates pairs where objective functions disagree on the optimal translation offset."),
            mo.as_html(_fig)
        ])
        plt.close()
    _out
    return


@app.cell
def _(df_reg, mo, plt, sns):
    if df_reg.empty:
        _out = mo.md("")
    else:
        # Boxplot comparing score gaps (confidence) across objective functions
        _fig, _ax = plt.subplots(figsize=(12, 6))
        sns.boxplot(
            data=df_reg, 
            x='objective_name', 
            y='score_gap', 
            hue='objective_name', 
            ax=_ax, 
            palette='Set2', 
            legend=False
        )
        _ax.set_title("Registration Confidence (Score Gap) Distribution by Objective Function")
        _ax.set_xlabel("Objective Function")
        _ax.set_ylabel("Score Gap (Best Score - Second Best)")
        _ax.grid(True, alpha=0.3)
        plt.setp(_ax.get_xticklabels(), rotation=30, ha='right')

        plt.tight_layout()
        _out = mo.vstack([
            mo.md("---"),
            mo.md("### 📈 Registration Confidence (Score Gap)"),
            mo.md("The difference between the best and second-best candidate offset correlation scores. Higher values suggest a distinct, reliable peak."),
            mo.as_html(_fig)
        ])
        plt.close()
    _out
    return


@app.cell
def _(df_reg, mo, plt, sns):
    if df_reg.empty:
        _out = mo.md("")
    else:
        # Sum of search boundary hits per objective
        boundary_hits = df_reg.groupby('objective_name')['is_best_on_search_boundary'].sum().reset_index()

        _fig, _ax = plt.subplots(figsize=(10, 5))
        sns.barplot(
            data=boundary_hits, 
            x='objective_name', 
            y='is_best_on_search_boundary', 
            hue='objective_name', 
            ax=_ax, 
            palette='Reds_d', 
            legend=False
        )
        _ax.set_title("Search Boundary Hits Count (Higher = Often Exceeded Search Radius)")
        _ax.set_xlabel("Objective Function")
        _ax.set_ylabel("Count of Boundary Hits")
        _ax.grid(True, alpha=0.2)
        plt.setp(_ax.get_xticklabels(), rotation=30, ha='right')

        plt.tight_layout()
        _out = mo.vstack([
            mo.md("---"),
            mo.md("### 🚨 Boundary Exceedances"),
            mo.md("Counts of how many times each objective function selected an offset lying on the search boundary radius. High count indicates the search space was restricted."),
            mo.as_html(_fig)
        ])
        plt.close()
    _out
    return


if __name__ == "__main__":
    app.run()
