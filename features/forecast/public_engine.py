"""Web-only inputs for the live policy. Keep historical models and their stamped code intact."""
from features.forecast import live_dashboard as dashboard


def impact_terms(engine, probs, vols, dates):
    """Store the model's unrounded, post-split impact factors once per refresh.

    Each group/date holds its modeled occurrence followed by day 0…7 impact
    fractions at the *predicted* volume. A reader can substitute an occurrence
    without rerunning inference, loading ML on Today, or mixing model versions.
    """
    return composition_terms(engine.specs["s4"], engine._compose_run(probs, vols, dates), dates)


def composition_terms(spec, composition, dates):
    """Use identical unrounded inputs in the public reader and offline replay."""
    history = composition.s3.history(spec)
    units = list(history.p.columns)
    curves = dashboard._C.x_curves(spec, units, history.v.to_numpy(), day_of=1.)
    return {
        str(date): {
            spec["legacy_group"][link]: [float(history.p.iat[i, j]), *curves[:, i, j].tolist()]
            for j, link in enumerate(units)
        }
        for i, date in enumerate(dates)
    }


class PublicLiveData(dashboard.LiveData):
    def _day_payload(self, frames, idx, feats, probs, vols, dates, observed, live):
        day = super()._day_payload(frames, idx, feats, probs, vols, dates, observed, live)
        if live and live.get("enabled") and dates[idx] == live.get("today"):
            day["_impact_terms"] = impact_terms(self, probs, vols, dates)
        return day

    def get_historical(self, date_str):
        history = super().get_historical(date_str)
        for day in history.get("predictions", {}).values():
            day.pop("_impact_terms", None)
        return history


LIVE = PublicLiveData()
