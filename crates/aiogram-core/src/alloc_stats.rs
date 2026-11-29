//! `alloc-stats` (bench builds only, B-02): a counting global allocator over the system one, so
//! the memory gate sees native allocations that tracemalloc can't (R04).
//!
//! Live and peak bytes are relaxed atomics: a few ns per allocation, paid by every native
//! allocation of a bench build (timings included). Release wheels never enable the feature.

use std::alloc::{GlobalAlloc, Layout, System};
use std::hint::black_box;
use std::sync::atomic::{AtomicUsize, Ordering};

use pyo3::prelude::*;

static LIVE: AtomicUsize = AtomicUsize::new(0);
static PEAK: AtomicUsize = AtomicUsize::new(0);

struct Counting;

// test builds: a per-thread counter too, for the decode tests (`decode/tests/alloc.rs`)
#[cfg(test)]
thread_local! {
    static THREAD_LIVE: std::cell::Cell<isize> = const { std::cell::Cell::new(0) };
}

#[cfg(test)]
fn thread_add(size: usize, sign: isize) {
    let bytes = isize::try_from(size).unwrap_or(isize::MAX);
    // `try_with`: the slot is gone while the thread exits
    let _ =
        THREAD_LIVE.try_with(|live| live.set(live.get().wrapping_add(sign.wrapping_mul(bytes))));
}

/// Bytes this thread allocated and has not freed (test builds).
#[cfg(test)]
pub(crate) fn thread_live() -> isize {
    THREAD_LIVE.with(std::cell::Cell::get)
}

fn grow(size: usize) {
    #[cfg(test)]
    thread_add(size, 1);
    let live = LIVE.fetch_add(size, Ordering::Relaxed) + size;
    PEAK.fetch_max(live, Ordering::Relaxed);
}

fn shrink(size: usize) {
    #[cfg(test)]
    thread_add(size, -1);
    LIVE.fetch_sub(size, Ordering::Relaxed);
}

// SAFETY: every method forwards to `System` with the caller's arguments unchanged; the counters
// only observe sizes.
unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        // SAFETY: forwarded as is (GlobalAlloc contract of the caller)
        let ptr = unsafe { System.alloc(layout) };
        if !ptr.is_null() {
            grow(layout.size());
        }
        ptr
    }

    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        // SAFETY: forwarded as is
        let ptr = unsafe { System.alloc_zeroed(layout) };
        if !ptr.is_null() {
            grow(layout.size());
        }
        ptr
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        // SAFETY: forwarded as is
        unsafe { System.dealloc(ptr, layout) };
        shrink(layout.size());
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        // SAFETY: forwarded as is
        let new = unsafe { System.realloc(ptr, layout, new_size) };
        if !new.is_null() {
            shrink(layout.size());
            grow(new_size);
        }
        new
    }
}

#[global_allocator]
static ALLOCATOR: Counting = Counting;

fn stats() -> (usize, usize) {
    (LIVE.load(Ordering::Relaxed), PEAK.load(Ordering::Relaxed))
}

/// `(live_bytes, peak_bytes)` of native allocations since the module loaded.
#[pyfunction(name = "_alloc_stats")]
fn py_alloc_stats() -> (usize, usize) {
    stats()
}

/// Self-check of the counter: allocates and fills a `Vec` of `nbytes`, returns the live-bytes
/// delta while it is held and the live-bytes delta after it is dropped.
#[pyfunction(name = "_alloc_stats_selfcheck")]
fn py_alloc_stats_selfcheck(py: Python<'_>, nbytes: usize) -> (isize, isize) {
    py.detach(|| selfcheck(nbytes))
}

fn selfcheck(nbytes: usize) -> (isize, isize) {
    let delta = |before: usize| stats().0.wrapping_sub(before).cast_signed();
    let before = stats().0;
    let block = black_box(vec![1u8; nbytes]);
    let held = delta(before);
    drop(block);
    (held, delta(before))
}

/// Adds the two functions as plain attributes: `add_function` would also list them in the
/// module's `__all__`, which the stub (default build, no feature) can't declare.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.setattr("_alloc_stats", wrap_pyfunction!(py_alloc_stats, m)?)?;
    m.setattr(
        "_alloc_stats_selfcheck",
        wrap_pyfunction!(py_alloc_stats_selfcheck, m)?,
    )
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_held_vec_is_counted_and_released() {
        // the per-thread counter: other test threads allocate concurrently
        let before = super::thread_live();
        let block = std::hint::black_box(vec![1u8; 1 << 20]);
        assert_eq!(super::thread_live() - before, 1 << 20);
        drop(block);
        assert_eq!(super::thread_live(), before);
        let (live, peak) = super::stats();
        assert!(peak >= live && peak >= 1 << 20);
    }
}
