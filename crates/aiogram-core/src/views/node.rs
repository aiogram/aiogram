//! What a view points at: one decoded document and a place inside it.

use std::ptr::NonNull;
use std::sync::Arc;

use crate::decode::UpdateError;
use crate::generated::types::Update;

/// One decoded update: its own bytes (R04: copied out of a `getUpdates` batch) and its tree.
/// Never mutated after it is built, so a pointer into `root` stays valid while the `Arc` lives.
pub(crate) struct Doc {
    pub(crate) raw: Arc<[u8]>,
    pub(crate) root: Root,
}

pub(crate) enum Root {
    Update(Update),
    /// a per-update decode failure (10 Layer 2): `Update.decode_error`
    Failed(UpdateError),
}

/// A value of type `T` inside a [`Doc`]: the document's `Arc` plus a pointer into its tree. A
/// child view costs one `Arc` increment and refers to no Python object of its parent.
pub(crate) struct Node<T> {
    doc: Arc<Doc>,
    ptr: NonNull<T>,
}

// SAFETY: `ptr` points into `doc`, which is immutable and shared (`Arc`), so it is read-only
// data reachable from any thread; `T: Sync` makes `&T` safe to share.
unsafe impl<T: Sync> Send for Node<T> {}
// SAFETY: see `Send`.
unsafe impl<T: Sync> Sync for Node<T> {}

impl<T> Node<T> {
    /// The root of `doc`, if `pick` finds one there.
    pub(crate) fn root(
        doc: Arc<Doc>,
        pick: impl for<'a> FnOnce(&'a Root) -> Option<&'a T>,
    ) -> Option<Self> {
        let ptr = NonNull::from(pick(&doc.root)?);
        Some(Self { doc, ptr })
    }

    pub(crate) fn get(&self) -> &T {
        // SAFETY: `ptr` came from a reference into `self.doc` (`root` / `child` / `each`, whose
        // closures return references tied to the value they are given), and `doc` is never
        // mutated or dropped while `self` holds the `Arc`.
        unsafe { self.ptr.as_ref() }
    }

    pub(crate) fn doc(&self) -> &Arc<Doc> {
        &self.doc
    }

    /// A value inside this one: `f`'s result borrows from its argument, so it lives in `doc`.
    pub(crate) fn child<U>(
        &self,
        f: impl for<'a> FnOnce(&'a T) -> Option<&'a U>,
    ) -> Option<Node<U>> {
        let ptr = NonNull::from(f(self.get())?);
        Some(Node {
            doc: Arc::clone(&self.doc),
            ptr,
        })
    }

    /// Every element of a slice inside this value.
    pub(crate) fn each<U>(
        &self,
        f: impl for<'a> FnOnce(&'a T) -> Option<&'a [U]>,
    ) -> Option<Vec<Node<U>>> {
        let items = f(self.get())?;
        Some(
            items
                .iter()
                .map(|item| Node {
                    doc: Arc::clone(&self.doc),
                    ptr: NonNull::from(item),
                })
                .collect(),
        )
    }
}
