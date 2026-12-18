"""Mass balance per subsystem and production-based demand per unit.

residual = sum(inflow) - sum(outflow) - expected_loss, in m3/h.
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor

from aquatwin.facility import Facility


def volume_m3(flow_m3h: pd.Series) -> float:
    """Volume over the whole period, with missing hours counted at the measured mean.

    Gaps are never interpolated hour by hour: bridging one across a shift change
    invents a spike of up to 25 m3/h in the balance.
    """
    return float(flow_m3h.mean() * len(flow_m3h)) if flow_m3h.notna().any() else 0.0


def expected_losses(flows: pd.DataFrame, facility: Facility) -> pd.DataFrame:
    """Known, non-leak losses per subsystem (m3/h)."""
    k = facility.expected_losses
    meter = {name: node.meter for name, node in facility.nodes.items()}
    out = pd.DataFrame(0.0, index=flows.index, columns=list(facility.subsystems))
    out["PROCESS"] = (
        k.cooling_evaporation_drift_ratio * flows[meter["COOLING_TOWER"]]
        + k.boiler_steam_ratio * flows[meter["BOILER"]]
        + k.product_moisture_m3_per_kg * flows["production_kgph"]
    )
    out["TREATMENT"] = k.sludge_ratio * flows[meter["WWTP"]]
    return out


def balance_residuals(flows: pd.DataFrame, facility: Facility) -> pd.DataFrame:
    """Hourly residual of every subsystem (m3/h). Positive means water is unaccounted for."""
    losses = expected_losses(flows, facility)
    return pd.DataFrame(
        {
            name: flows[s.inputs].sum(axis=1, skipna=False) - flows[s.outputs].sum(axis=1, skipna=False) - losses[name]
            for name, s in facility.subsystems.items()
        }
    )


def expected_demand(flows: pd.DataFrame, facility: Facility) -> pd.DataFrame:
    """Production-based expected flow of each unit meter (m3/h).

    Fitted from the readings themselves: Huber loss keeps unlabeled faults from
    bending the line, and the simulator's true coefficients are never used.
    """
    out = {}
    for meter in facility.unit_meters:
        valid = flows[["production_kgph", meter]].dropna()
        # kg/h -> t/h so both regression inputs are of similar scale
        fit = HuberRegressor().fit(valid[["production_kgph"]].to_numpy() / 1000, valid[meter].to_numpy())
        out[meter] = fit.intercept_ + fit.coef_[0] * flows["production_kgph"] / 1000
    return pd.DataFrame(out)


def demand_residuals(flows: pd.DataFrame, facility: Facility) -> pd.DataFrame:
    """Unit meter reading minus its production-based expectation (m3/h)."""
    expected = expected_demand(flows, facility)
    return flows[expected.columns] - expected


def robust_z(values: pd.DataFrame) -> pd.DataFrame:
    """Column-wise (x - median) / (1.4826 * MAD); 1.4826 makes MAD comparable to a Gaussian sigma."""
    center = values.median()
    mad = (values - center).abs().median()
    return (values - center) / (1.4826 * mad.replace(0, np.nan))
