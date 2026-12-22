//! Stateful interpretation of continuous `wl_pointer.axis` frames. There are no timers/wakeups:
//! only legacy sources without guaranteed stop events need a gap between frames.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Browse {
    Item(isize),
    Page(bool),
}

#[derive(Debug, Default, Clone)]
pub(crate) struct Gesture {
    sums: [f32; 2],
    active: [bool; 2],
    fired: bool,
    last_ms: Option<u32>,
}

impl Gesture {
    pub(crate) fn frame(
        &mut self,
        time_ms: u32,
        delta: [f32; 2],
        stop: [bool; 2],
        needs_idle_fallback: bool,
        threshold: f32,
    ) -> Option<Browse> {
        if needs_idle_fallback && self.last_ms.is_some_and(|t| time_ms.wrapping_sub(t) > 220) {
            *self = Self::default();
        }
        self.last_ms = Some(time_ms);
        for (i, d) in delta.into_iter().enumerate() {
            if d != 0.0 && d.is_finite() {
                self.active[i] = true;
                if self.sums[i] * d < 0.0 { self.sums[i] = 0.0; }
                self.sums[i] += d;
            }
        }
        let [x, y] = self.sums;
        let threshold = threshold.max(1.0);
        // Pick the dominant axis only at the threshold; minor diagonal motion cannot both
        // change category and move selection. Even a dense stream performs one action per lift.
        let mut out = None;
        if !self.fired && x.abs().max(y.abs()) >= threshold {
            self.fired = true;
            out = Some(if x.abs() > y.abs() {
                Browse::Item(if x < 0.0 { 1 } else { -1 })
            } else {
                Browse::Page(y < 0.0)
            });
        }
        for (i, ended) in stop.into_iter().enumerate() {
            if ended { self.active[i] = false; }
        }
        if self.active == [false, false] {
            *self = Self::default();
        }
        out
    }
}
#[cfg(test)]
mod tests {
    use super::{Browse, Gesture};

    #[test]
    fn horizontal_deliberate_swipes_select_once_then_lift_or_reverse() {
        let mut g = Gesture::default();
        let mut f = |t, v, end| g.frame(t, [v, 0.], [end, false], false, 40.);
        assert_eq!(f(1, -12., false), None);
        assert_eq!(f(2, -15., false), None);
        assert_eq!(f(3, -14., false), Some(Browse::Item(1)));
        for t in 4..70 { assert_eq!(f(t, -40., false), None); }
        assert_eq!(f(800, 48., false), None); // still down, even after a pause
        assert_eq!(f(801, 0., true), None);
        assert_eq!(f(810, -19., false), None);
        assert_eq!(f(811, 35., false), None); // initial direction discarded
        assert_eq!(f(812, 6., true), Some(Browse::Item(-1)));
        assert_eq!(f(813, 40., true), Some(Browse::Item(-1)));
    }

    #[test]
    fn diagonal_axis_lock_lasts_until_both_active_axes_end() {
        let mut g = Gesture::default();
        assert_eq!(g.frame(1, [-24., -16.], [false; 2], false, 40.), None);
        assert_eq!(g.frame(2, [-21., -12.], [false; 2], false, 40.), Some(Browse::Item(1)));
        assert_eq!(g.frame(3, [0., 0.], [true, false], false, 40.), None);
        assert_eq!(g.frame(4, [0., -60.], [false, true], false, 40.), None);
        assert_eq!(g.frame(5, [-8., -50.], [true; 2], false, 40.), Some(Browse::Page(true)));
        assert_eq!(g.frame(6, [0., 42.], [false, true], false, 40.), Some(Browse::Page(false)));
    }

    #[test]
    fn lift_resets_subthreshold_values_and_legacy_source_may_omit_stop() {
        let mut g = Gesture::default();
        assert_eq!(g.frame(1, [-25., 0.], [true, false], false, 40.), None);
        assert_eq!(g.frame(2, [-26., 0.], [true, false], false, 40.), None);
        assert_eq!(g.frame(u32::MAX-15, [0., -21.], [false; 2], true, 40.), None);
        assert_eq!(g.frame(7, [0., -20.], [false; 2], true, 40.), Some(Browse::Page(true)));
        assert_eq!(g.frame(13, [0., -85.], [false; 2], true, 40.), None);
        assert_eq!(g.frame(300, [-50., 0.], [false; 2], true, 40.), Some(Browse::Item(1)));
    }
}
