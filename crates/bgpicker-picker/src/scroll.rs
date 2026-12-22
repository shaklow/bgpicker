//! Turn a stream of Wayland axis frames into one direction-locked interaction.
//! Horizontal motion is displacement, not a series of button presses. Finger
//! sources end on axis_stop; only legacy/continuous sources need an idle timer.

const LEGACY_IDLE_MS: u32 = 220;

#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) enum Browse {
    Horizontal(f32),
    Page(bool),
}

#[derive(Debug, Default, Clone, Copy, PartialEq)]
enum Axis {
    #[default]
    Undecided,
    Horizontal,
    Vertical,
    Consumed,
}

#[derive(Debug, Default, Clone)]
pub(crate) struct Gesture {
    sums: [f32; 2],
    active: [bool; 2],
    axis: Axis,
    legacy_last_ms: Option<u32>,
    idle_remaining_s: Option<f32>,
}

impl Gesture {
    pub(crate) fn interrupted(&mut self) {
        // Keep swallowing any tail until both axes stop (or the legacy source times out).
        if self.active != [false; 2] {
            self.axis = Axis::Consumed;
        }
    }

    pub(crate) fn expired_before(&self, time: u32) -> bool {
        self.legacy_last_ms
            .is_some_and(|prev| time.wrapping_sub(prev) > LEGACY_IDLE_MS)
    }

    pub(crate) fn idle_remaining(&self) -> Option<f32> {
        self.idle_remaining_s
    }

    pub(crate) fn tick(&mut self, dt: f32) -> bool {
        if let Some(left) = self.idle_remaining_s.as_mut() {
            *left -= dt;
            if *left <= 0.0 {
                *self = Self::default();
                return true;
            }
        }
        false
    }

    /// Returns the current frame's action *and* whether this frame ended the
    /// gesture. The final frame can contain meaningful motion as well as stops.
    pub(crate) fn frame(
        &mut self, time_ms: u32, [dx, dy]: [f32; 2], stop: [bool; 2],
        legacy: bool, threshold: f32, allowed: bool,
    ) -> (Option<Browse>, bool) {
        let dx = if dx.is_finite() { dx } else { 0.0 };
        let dy = if dy.is_finite() { dy } else { 0.0 };
        for (i, d) in [dx, dy].into_iter().enumerate() {
            self.active[i] |= d != 0.0;
        }
        if !allowed { self.interrupted(); }
        let threshold = threshold.max(1.0);
        let slop = threshold.min(6.0);
        let mut action = None;
        match self.axis {
            Axis::Undecided => {
                self.sums[0] += dx;
                self.sums[1] += dy;
                let [x, y] = self.sums;
                // Small ambiguous diagonals wait; at the usual threshold the
                // dominant axis wins (ties are vertical, as before).
                if x.abs().max(y.abs()) >= slop
                    && (x.abs().max(y.abs()) >= threshold
                        || x.abs().max(y.abs()) > 1.5 * x.abs().min(y.abs()))
                {
                    if x.abs() > y.abs() {
                        self.axis = Axis::Horizontal;
                        action = Some(Browse::Horizontal(x));
                    } else {
                        self.axis = Axis::Vertical;
                    }
                }
            }
            Axis::Horizontal if dx != 0.0 => action = Some(Browse::Horizontal(dx)),
            Axis::Vertical => {
                if dy * self.sums[1] < 0.0 { self.sums[1] = 0.0; }
                self.sums[1] += dy;
            }
            _ => {}
        }
        if self.axis == Axis::Vertical && self.sums[1].abs() >= threshold {
            action = Some(Browse::Page(self.sums[1] < 0.0));
            self.axis = Axis::Consumed;
        }
        for (i, ended) in stop.into_iter().enumerate() {
            if ended { self.active[i] = false; }
        }
        let ended = self.active == [false; 2];
        if ended {
            *self = Self::default();
        } else {
            self.legacy_last_ms = legacy.then_some(time_ms);
            self.idle_remaining_s = legacy.then_some(LEGACY_IDLE_MS as f32 / 1000.0);
        }
        (action, ended)
    }
}

#[cfg(test)]
mod tests {
    use super::{Browse::*, Gesture};

    #[test]
    fn horizontal_keeps_residual_and_reversal_until_both_axes_stop() {
        let mut g = Gesture::default();
        assert_eq!(g.frame(1, [-3., -2.], [false;2], false, 40., true), (None, false));
        assert_eq!(g.frame(2, [-12., 0.], [false;2], false, 40., true), (Some(Horizontal(-15.)), false));
        assert_eq!(g.frame(3, [55., -90.], [false;2], false, 40., true), (Some(Horizontal(55.)), false));
        assert!(!g.tick(2.0)); // finger rests; never an idle timeout
        assert_eq!(g.frame(800, [-2., 0.], [true,false], false, 40., true), (Some(Horizontal(-2.)), false));
        assert_eq!(g.frame(801, [0., -60.], [false,true], false, 40., true), (None, true));
        assert_eq!(g.frame(802, [-5., -55.], [true;2], false, 40., true), (Some(Page(true)), true));
    }

    #[test]
    fn vertical_only_once_and_legacy_idle_is_one_shot() {
        let mut g = Gesture::default();
        assert_eq!(g.frame(u32::MAX-8, [-1., 16.], [false;2], true, 40., true).0, None);
        assert!(!g.expired_before(2));
        assert_eq!(g.frame(2, [0., 30.], [false;2], true, 40., true).0, Some(Page(false)));
        assert_eq!(g.frame(10, [-100., 60.], [false;2], true, 40., true).0, None);
        assert!(g.expired_before(250));
        assert!(!g.tick(0.1));
        assert!(g.tick(0.13));
        assert!(!g.tick(1.0));
        assert_eq!(g.frame(300, [30., 0.], [true,false], true, 40., true), (Some(Horizontal(30.)), true));
    }

    #[test]
    fn blocked_stream_cannot_resume_after_navigation_unblocks() {
        let mut g = Gesture::default();
        assert_eq!(g.frame(1, [18., 0.], [false;2], false, 40., false), (None,false));
        assert_eq!(g.frame(2, [180., 0.], [true;2], false, 40., true), (None,true));
        assert_eq!(g.frame(3, [45., 0.], [true;2], false, 40., true), (Some(Horizontal(45.)),true));
    }
}
