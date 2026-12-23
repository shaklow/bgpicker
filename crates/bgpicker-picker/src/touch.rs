//! Single-finger direct manipulation. Distances are surface-local logical pixels,
//! not buffer pixels or wheel units. Extra contacts suppress the whole sequence.
use std::collections::BTreeSet;

#[derive(Clone, Debug, PartialEq)]
pub enum TouchPoint {
    Down { id: i32, time: u32, x: f32, y: f32 },
    Motion { id: i32, x: f32, y: f32 },
    Up { id: i32, time: u32 },
}

#[derive(Clone, Debug, PartialEq)]
pub(crate) enum Target {
    Card(String),
    Mode(usize),
    Transition(usize),
    Search,
    Backdrop,
}

#[derive(Clone, Debug)]
pub(crate) enum Action {
    Drag(f32),
    Snap,
    Page(bool),
    Tap(Target, [f32; 2]),
}

const TAP_SLOP: f32 = 10.0;
const PAGE_DISTANCE: f32 = 48.0;
const TAP_MAX_MS: u32 = 500;

#[derive(Clone, Copy, PartialEq, Debug)]
enum Axis {
    Pending,
    Horizontal,
    Vertical,
    Spent,
}

#[derive(Clone, Debug)]
struct Contact {
    id: i32,
    start_time: u32,
    start: [f32; 2],
    last: [f32; 2],
    target: Target,
    axis: Axis,
    can_tap: bool,
    can_browse: bool,
}

#[derive(Clone, Default, Debug)]
pub(crate) struct Contacts {
    ids: BTreeSet<i32>,
    primary: Option<Contact>,
}

impl Contacts {
    pub fn active(&self) -> bool {
        !self.ids.is_empty()
    }

    // Do not turn a finger left on the glass into a new tap after cancellation.
    pub fn interrupt(&mut self) -> Option<Action> {
        self.primary
            .take()
            .and_then(|c| (c.axis == Axis::Horizontal).then_some(Action::Snap))
    }

    pub fn down(
        &mut self,
        id: i32,
        time: u32,
        pos: [f32; 2],
        target: Option<Target>,
    ) -> Option<Action> {
        let fresh = !self.active();
        self.ids.insert(id);
        if !fresh {
            return self.interrupt();
        }
        self.primary = target
            .filter(|_| pos.iter().all(|v| v.is_finite()))
            .map(|target| Contact {
                id,
                start_time: time,
                start: pos,
                last: pos,
                axis: Axis::Pending,
                can_tap: true,
                can_browse: matches!(target, Target::Card(_) | Target::Backdrop),
                target,
            });
        None
    }

    pub fn motion(&mut self, id: i32, pos: [f32; 2]) -> Option<Action> {
        let c = self.primary.as_mut().filter(|c| c.id == id)?;
        if !pos.iter().all(|v| v.is_finite()) {
            return self.interrupt();
        }
        let [dx, dy] = [pos[0] - c.start[0], pos[1] - c.start[1]];
        let step = pos[0] - c.last[0];
        c.last = pos;
        if c.axis == Axis::Pending {
            if dx.hypot(dy) < TAP_SLOP {
                return None;
            }
            c.can_tap = false; // also a diagonal that later returns to its origin
            if !c.can_browse {
                c.axis = Axis::Spent;
                return None;
            }
            let major = dx.abs().max(dy.abs());
            if major < 24.0 && major < 1.25 * dx.abs().min(dy.abs()) {
                return None;
            }
            if dx.abs() > dy.abs() {
                c.axis = Axis::Horizontal;
                return Some(Action::Drag(dx));
            }
            c.axis = Axis::Vertical;
        }
        match c.axis {
            Axis::Horizontal if step != 0.0 => Some(Action::Drag(step)),
            Axis::Vertical if dy.abs() >= PAGE_DISTANCE => {
                c.axis = Axis::Spent;
                Some(Action::Page(dy < 0.0))
            }
            _ => None,
        }
    }

    pub fn up(&mut self, id: i32, time: u32) -> Option<Action> {
        self.ids.remove(&id);
        if self.primary.as_ref().is_none_or(|c| c.id != id) {
            return None;
        }
        let c = self.primary.take()?;
        match c.axis {
            Axis::Pending if c.can_tap && time.wrapping_sub(c.start_time) <= TAP_MAX_MS => {
                Some(Action::Tap(c.target, c.last))
            }
            Axis::Horizontal => Some(Action::Snap),
            _ => None,
        }
    }
}
