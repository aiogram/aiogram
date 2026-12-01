//! `Message` view. Written once by a script over the `MESSAGE` table, maintained by hand: a
//! getter's field id must stay its table id (`tests/test_core/test_views.py` compares every getter
//! with the 3.x model).

use super::chat::CHAT_MODEL;
use super::inaccessible_message::MAYBE_INACCESSIBLE_MESSAGE;
use super::inline_keyboard::INLINE_KEYBOARD_MARKUP_MODEL;
use super::link_preview_options::LINK_PREVIEW_OPTIONS_MODEL;
use super::message_entity::MESSAGE_ENTITY_MODEL;
use super::message_origin::MESSAGE_ORIGIN;
use super::photo_size::PHOTO_SIZE_MODEL;
use super::text_quote::TEXT_QUOTE_MODEL;
use super::user::USER_MODEL;
use crate::views::model::Kid;
use pyo3::prelude::*;

use super::inaccessible_message::{PyMaybeInaccessibleMessage, maybe_inaccessible};
use super::message_origin::message_origin;
use super::{
    PyChat, PyInlineKeyboardMarkup, PyLinkPreviewOptions, PyMessageEntity, PyPhotoSize,
    PyTextQuote, PyUser, view,
};
use crate::decode::cold_get;
use crate::generated::types::{MESSAGE, Message, MessageCold as C, message_field as F};
use crate::views::convert;

view!(
    PyMessage(Message, MESSAGE, 2),
    "Message",
    extends = PyMaybeInaccessibleMessage,
    model = MESSAGE_MODEL,
    kids = [
        (F::CHAT, Kid::Obj(&CHAT_MODEL)),
        (F::FROM, Kid::Obj(&USER_MODEL)),
        (F::SENDER_CHAT, Kid::Obj(&CHAT_MODEL)),
        (F::SENDER_BUSINESS_BOT, Kid::Obj(&USER_MODEL)),
        (F::FORWARD_ORIGIN, Kid::Union(&MESSAGE_ORIGIN)),
        (F::REPLY_TO_MESSAGE, Kid::Obj(&MESSAGE_MODEL)),
        (F::QUOTE, Kid::Obj(&TEXT_QUOTE_MODEL)),
        (F::VIA_BOT, Kid::Obj(&USER_MODEL)),
        (F::GUEST_BOT_CALLER_USER, Kid::Obj(&USER_MODEL)),
        (F::GUEST_BOT_CALLER_CHAT, Kid::Obj(&CHAT_MODEL)),
        (F::ENTITIES, Kid::List(&Kid::Obj(&MESSAGE_ENTITY_MODEL))),
        (
            F::LINK_PREVIEW_OPTIONS,
            Kid::Obj(&LINK_PREVIEW_OPTIONS_MODEL)
        ),
        (F::PHOTO, Kid::List(&Kid::Obj(&PHOTO_SIZE_MODEL))),
        (
            F::CAPTION_ENTITIES,
            Kid::List(&Kid::Obj(&MESSAGE_ENTITY_MODEL))
        ),
        (F::NEW_CHAT_MEMBERS, Kid::List(&Kid::Obj(&USER_MODEL))),
        (F::LEFT_CHAT_MEMBER, Kid::Obj(&USER_MODEL)),
        (F::NEW_CHAT_PHOTO, Kid::List(&Kid::Obj(&PHOTO_SIZE_MODEL))),
        (F::PINNED_MESSAGE, Kid::Union(&MAYBE_INACCESSIBLE_MESSAGE)),
        (F::REPLY_MARKUP, Kid::Obj(&INLINE_KEYBOARD_MARKUP_MODEL)),
        (F::RECEIVER_USER, Kid::Obj(&USER_MODEL)),
    ],
    consts = [],
    sig = "(*, message_id, date, chat, message_thread_id=None, direct_messages_topic=None, from_user=None, sender_chat=None, sender_boost_count=None, sender_business_bot=None, sender_tag=None, guest_query_id=None, business_connection_id=None, forward_origin=None, is_topic_message=None, is_automatic_forward=None, reply_to_message=None, external_reply=None, quote=None, reply_to_story=None, reply_to_checklist_task_id=None, reply_to_poll_option_id=None, via_bot=None, guest_bot_caller_user=None, guest_bot_caller_chat=None, edit_date=None, has_protected_content=None, is_from_offline=None, is_paid_post=None, media_group_id=None, author_signature=None, paid_star_count=None, text=None, entities=None, link_preview_options=None, suggested_post_info=None, effect_id=None, animation=None, audio=None, document=None, live_photo=None, paid_media=None, photo=None, sticker=None, story=None, video=None, video_note=None, voice=None, caption=None, caption_entities=None, show_caption_above_media=None, has_media_spoiler=None, checklist=None, contact=None, dice=None, game=None, poll=None, venue=None, location=None, new_chat_members=None, left_chat_member=None, chat_owner_left=None, chat_owner_changed=None, new_chat_title=None, new_chat_photo=None, delete_chat_photo=None, group_chat_created=None, supergroup_chat_created=None, channel_chat_created=None, message_auto_delete_timer_changed=None, migrate_to_chat_id=None, migrate_from_chat_id=None, pinned_message=None, invoice=None, successful_payment=None, refunded_payment=None, users_shared=None, chat_shared=None, gift=None, unique_gift=None, gift_upgrade_sent=None, connected_website=None, write_access_allowed=None, passport_data=None, proximity_alert_triggered=None, boost_added=None, chat_background_set=None, checklist_tasks_done=None, checklist_tasks_added=None, direct_message_price_changed=None, forum_topic_created=None, forum_topic_edited=None, forum_topic_closed=None, forum_topic_reopened=None, general_forum_topic_hidden=None, general_forum_topic_unhidden=None, giveaway_created=None, giveaway=None, giveaway_winners=None, giveaway_completed=None, managed_bot_created=None, paid_message_price_changed=None, poll_option_added=None, poll_option_deleted=None, suggested_post_approved=None, suggested_post_approval_failed=None, suggested_post_declined=None, suggested_post_paid=None, suggested_post_refunded=None, video_chat_scheduled=None, video_chat_started=None, video_chat_ended=None, video_chat_participants_invited=None, web_app_data=None, reply_markup=None, rich_message=None, receiver_user=None, ephemeral_message_id=None, community_chat_added=None, community_chat_removed=None, community_chat_joined=None, widget=None, paid_messages_waived=None, ton_wallet_transfer=None, **extras)",
    {
        #[getter]
        fn message_id(&self) -> i64 {
            let m = self.0.data();
            m.message_id
        }

        #[getter]
        fn date<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.time(py, F::DATE, |m| Some(m.date.0))
        }

        #[getter]
        fn chat<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(py, F::CHAT, |m| Some(&m.chat), PyChat)
        }

        #[getter]
        fn message_thread_id(&self) -> Option<i64> {
            let m = self.0.data();
            m.message_thread_id
        }

        #[getter]
        fn direct_messages_topic(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "direct_messages_topic"))
        }

        #[getter]
        fn from_user<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(py, F::FROM, |m| m.from_user.as_ref(), PyUser)
        }

        #[getter]
        fn sender_chat<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::SENDER_CHAT,
                |m| match cold_get(&m.cold, F::SENDER_CHAT) {
                    Some(C::SenderChat(v)) => Some(&**v),
                    _ => None,
                },
                PyChat,
            )
        }

        #[getter]
        fn sender_boost_count(&self) -> Option<i64> {
            match cold_get(&self.0.data().cold, F::SENDER_BOOST_COUNT) {
                Some(C::SenderBoostCount(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn sender_business_bot<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::SENDER_BUSINESS_BOT,
                |m| match cold_get(&m.cold, F::SENDER_BUSINESS_BOT) {
                    Some(C::SenderBusinessBot(v)) => Some(&**v),
                    _ => None,
                },
                PyUser,
            )
        }

        #[getter]
        fn sender_tag<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::SENDER_TAG, |m| {
                match cold_get(&m.cold, F::SENDER_TAG) {
                    Some(C::SenderTag(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn guest_query_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::GUEST_QUERY_ID, |m| {
                match cold_get(&m.cold, F::GUEST_QUERY_ID) {
                    Some(C::GuestQueryId(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn business_connection_id<'py>(
            &self,
            py: Python<'py>,
        ) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::BUSINESS_CONNECTION_ID, |m| {
                match cold_get(&m.cold, F::BUSINESS_CONNECTION_ID) {
                    Some(C::BusinessConnectionId(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn forward_origin<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            let view = &self.0;
            view.cached(py, F::FORWARD_ORIGIN, || {
                view.node
                    .child(|m| match cold_get(&m.cold, F::FORWARD_ORIGIN) {
                        Some(C::ForwardOrigin(v)) => Some(&**v),
                        _ => None,
                    })
                    .map(|node| message_origin(py, view, node))
                    .transpose()
            })
        }

        #[getter]
        fn is_topic_message(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::IS_TOPIC_MESSAGE) {
                Some(C::IsTopicMessage(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn is_automatic_forward(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::IS_AUTOMATIC_FORWARD) {
                Some(C::IsAutomaticForward(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn reply_to_message<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::REPLY_TO_MESSAGE,
                |m| m.reply_to_message.as_deref(),
                PyMessage,
            )
        }

        #[getter]
        fn external_reply(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "external_reply"))
        }

        #[getter]
        fn quote<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::QUOTE,
                |m| match cold_get(&m.cold, F::QUOTE) {
                    Some(C::Quote(v)) => Some(&**v),
                    _ => None,
                },
                PyTextQuote,
            )
        }

        #[getter]
        fn reply_to_story(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "reply_to_story"))
        }

        #[getter]
        fn reply_to_checklist_task_id(&self) -> Option<i64> {
            match cold_get(&self.0.data().cold, F::REPLY_TO_CHECKLIST_TASK_ID) {
                Some(C::ReplyToChecklistTaskId(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn reply_to_poll_option_id<'py>(
            &self,
            py: Python<'py>,
        ) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::REPLY_TO_POLL_OPTION_ID, |m| {
                match cold_get(&m.cold, F::REPLY_TO_POLL_OPTION_ID) {
                    Some(C::ReplyToPollOptionId(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn via_bot<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::VIA_BOT,
                |m| match cold_get(&m.cold, F::VIA_BOT) {
                    Some(C::ViaBot(v)) => Some(&**v),
                    _ => None,
                },
                PyUser,
            )
        }

        #[getter]
        fn guest_bot_caller_user<'py>(
            &self,
            py: Python<'py>,
        ) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::GUEST_BOT_CALLER_USER,
                |m| match cold_get(&m.cold, F::GUEST_BOT_CALLER_USER) {
                    Some(C::GuestBotCallerUser(v)) => Some(&**v),
                    _ => None,
                },
                PyUser,
            )
        }

        #[getter]
        fn guest_bot_caller_chat<'py>(
            &self,
            py: Python<'py>,
        ) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::GUEST_BOT_CALLER_CHAT,
                |m| match cold_get(&m.cold, F::GUEST_BOT_CALLER_CHAT) {
                    Some(C::GuestBotCallerChat(v)) => Some(&**v),
                    _ => None,
                },
                PyChat,
            )
        }

        #[getter]
        fn edit_date(&self) -> Option<i64> {
            match cold_get(&self.0.data().cold, F::EDIT_DATE) {
                Some(C::EditDate(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn has_protected_content(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::HAS_PROTECTED_CONTENT) {
                Some(C::HasProtectedContent(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn is_from_offline(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::IS_FROM_OFFLINE) {
                Some(C::IsFromOffline(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn is_paid_post(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::IS_PAID_POST) {
                Some(C::IsPaidPost(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn media_group_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::MEDIA_GROUP_ID, |m| {
                match cold_get(&m.cold, F::MEDIA_GROUP_ID) {
                    Some(C::MediaGroupId(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn author_signature<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::AUTHOR_SIGNATURE, |m| {
                match cold_get(&m.cold, F::AUTHOR_SIGNATURE) {
                    Some(C::AuthorSignature(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn paid_star_count(&self) -> Option<i64> {
            match cold_get(&self.0.data().cold, F::PAID_STAR_COUNT) {
                Some(C::PaidStarCount(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn text<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::TEXT, |m| m.text.as_deref())
        }

        #[getter]
        fn entities<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .tuple(py, F::ENTITIES, |m| m.entities.as_deref(), PyMessageEntity)
        }

        #[getter]
        fn link_preview_options<'py>(
            &self,
            py: Python<'py>,
        ) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::LINK_PREVIEW_OPTIONS,
                |m| match cold_get(&m.cold, F::LINK_PREVIEW_OPTIONS) {
                    Some(C::LinkPreviewOptions(v)) => Some(&**v),
                    _ => None,
                },
                PyLinkPreviewOptions,
            )
        }

        #[getter]
        fn suggested_post_info(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "suggested_post_info"))
        }

        #[getter]
        fn effect_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::EFFECT_ID, |m| {
                match cold_get(&m.cold, F::EFFECT_ID) {
                    Some(C::EffectId(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn animation(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "animation"))
        }

        #[getter]
        fn audio(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "audio"))
        }

        #[getter]
        fn document(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "document"))
        }

        #[getter]
        fn live_photo(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "live_photo"))
        }

        #[getter]
        fn paid_media(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "paid_media"))
        }

        #[getter]
        fn photo<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .tuple(py, F::PHOTO, |m| m.photo.as_deref(), PyPhotoSize)
        }

        #[getter]
        fn sticker(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "sticker"))
        }

        #[getter]
        fn story(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "story"))
        }

        #[getter]
        fn video(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "video"))
        }

        #[getter]
        fn video_note(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "video_note"))
        }

        #[getter]
        fn voice(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "voice"))
        }

        #[getter]
        fn caption<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::CAPTION, |m| m.caption.as_deref())
        }

        #[getter]
        fn caption_entities<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.tuple(
                py,
                F::CAPTION_ENTITIES,
                |m| m.caption_entities.as_deref(),
                PyMessageEntity,
            )
        }

        #[getter]
        fn show_caption_above_media(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::SHOW_CAPTION_ABOVE_MEDIA) {
                Some(C::ShowCaptionAboveMedia(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn has_media_spoiler(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::HAS_MEDIA_SPOILER) {
                Some(C::HasMediaSpoiler(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn checklist(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "checklist"))
        }

        #[getter]
        fn contact(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "contact"))
        }

        #[getter]
        fn dice(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "dice"))
        }

        #[getter]
        fn game(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "game"))
        }

        #[getter]
        fn poll(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "poll"))
        }

        #[getter]
        fn venue(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "venue"))
        }

        #[getter]
        fn location(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "location"))
        }

        #[getter]
        fn new_chat_members<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.tuple(
                py,
                F::NEW_CHAT_MEMBERS,
                |m| match cold_get(&m.cold, F::NEW_CHAT_MEMBERS) {
                    Some(C::NewChatMembers(v)) => Some(&**v),
                    _ => None,
                },
                PyUser,
            )
        }

        #[getter]
        fn left_chat_member<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::LEFT_CHAT_MEMBER,
                |m| match cold_get(&m.cold, F::LEFT_CHAT_MEMBER) {
                    Some(C::LeftChatMember(v)) => Some(&**v),
                    _ => None,
                },
                PyUser,
            )
        }

        #[getter]
        fn chat_owner_left(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "chat_owner_left"))
        }

        #[getter]
        fn chat_owner_changed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "chat_owner_changed"))
        }

        #[getter]
        fn new_chat_title<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::NEW_CHAT_TITLE, |m| {
                match cold_get(&m.cold, F::NEW_CHAT_TITLE) {
                    Some(C::NewChatTitle(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn new_chat_photo<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.tuple(
                py,
                F::NEW_CHAT_PHOTO,
                |m| match cold_get(&m.cold, F::NEW_CHAT_PHOTO) {
                    Some(C::NewChatPhoto(v)) => Some(&**v),
                    _ => None,
                },
                PyPhotoSize,
            )
        }

        #[getter]
        fn delete_chat_photo(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::DELETE_CHAT_PHOTO) {
                Some(C::DeleteChatPhoto(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn group_chat_created(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::GROUP_CHAT_CREATED) {
                Some(C::GroupChatCreated(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn supergroup_chat_created(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::SUPERGROUP_CHAT_CREATED) {
                Some(C::SupergroupChatCreated(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn channel_chat_created(&self) -> Option<bool> {
            match cold_get(&self.0.data().cold, F::CHANNEL_CHAT_CREATED) {
                Some(C::ChannelChatCreated(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn message_auto_delete_timer_changed(&self) -> PyResult<()> {
            Err(convert::opaque(
                "Message",
                "message_auto_delete_timer_changed",
            ))
        }

        #[getter]
        fn migrate_to_chat_id(&self) -> Option<i64> {
            match cold_get(&self.0.data().cold, F::MIGRATE_TO_CHAT_ID) {
                Some(C::MigrateToChatId(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn migrate_from_chat_id(&self) -> Option<i64> {
            match cold_get(&self.0.data().cold, F::MIGRATE_FROM_CHAT_ID) {
                Some(C::MigrateFromChatId(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn pinned_message<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            let view = &self.0;
            view.cached(py, F::PINNED_MESSAGE, || {
                view.node
                    .child(|m| match cold_get(&m.cold, F::PINNED_MESSAGE) {
                        Some(C::PinnedMessage(v)) => Some(&**v),
                        _ => None,
                    })
                    .map(|node| maybe_inaccessible(py, view, node))
                    .transpose()
            })
        }

        #[getter]
        fn invoice(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "invoice"))
        }

        #[getter]
        fn successful_payment(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "successful_payment"))
        }

        #[getter]
        fn refunded_payment(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "refunded_payment"))
        }

        #[getter]
        fn users_shared(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "users_shared"))
        }

        #[getter]
        fn chat_shared(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "chat_shared"))
        }

        #[getter]
        fn gift(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "gift"))
        }

        #[getter]
        fn unique_gift(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "unique_gift"))
        }

        #[getter]
        fn gift_upgrade_sent(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "gift_upgrade_sent"))
        }

        #[getter]
        fn connected_website<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, F::CONNECTED_WEBSITE, |m| {
                match cold_get(&m.cold, F::CONNECTED_WEBSITE) {
                    Some(C::ConnectedWebsite(v)) => Some(&**v),
                    _ => None,
                }
            })
        }

        #[getter]
        fn write_access_allowed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "write_access_allowed"))
        }

        #[getter]
        fn passport_data(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "passport_data"))
        }

        #[getter]
        fn proximity_alert_triggered(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "proximity_alert_triggered"))
        }

        #[getter]
        fn boost_added(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "boost_added"))
        }

        #[getter]
        fn chat_background_set(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "chat_background_set"))
        }

        #[getter]
        fn checklist_tasks_done(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "checklist_tasks_done"))
        }

        #[getter]
        fn checklist_tasks_added(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "checklist_tasks_added"))
        }

        #[getter]
        fn direct_message_price_changed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "direct_message_price_changed"))
        }

        #[getter]
        fn forum_topic_created(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "forum_topic_created"))
        }

        #[getter]
        fn forum_topic_edited(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "forum_topic_edited"))
        }

        #[getter]
        fn forum_topic_closed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "forum_topic_closed"))
        }

        #[getter]
        fn forum_topic_reopened(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "forum_topic_reopened"))
        }

        #[getter]
        fn general_forum_topic_hidden(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "general_forum_topic_hidden"))
        }

        #[getter]
        fn general_forum_topic_unhidden(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "general_forum_topic_unhidden"))
        }

        #[getter]
        fn giveaway_created(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "giveaway_created"))
        }

        #[getter]
        fn giveaway(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "giveaway"))
        }

        #[getter]
        fn giveaway_winners(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "giveaway_winners"))
        }

        #[getter]
        fn giveaway_completed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "giveaway_completed"))
        }

        #[getter]
        fn managed_bot_created(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "managed_bot_created"))
        }

        #[getter]
        fn paid_message_price_changed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "paid_message_price_changed"))
        }

        #[getter]
        fn poll_option_added(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "poll_option_added"))
        }

        #[getter]
        fn poll_option_deleted(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "poll_option_deleted"))
        }

        #[getter]
        fn suggested_post_approved(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "suggested_post_approved"))
        }

        #[getter]
        fn suggested_post_approval_failed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "suggested_post_approval_failed"))
        }

        #[getter]
        fn suggested_post_declined(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "suggested_post_declined"))
        }

        #[getter]
        fn suggested_post_paid(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "suggested_post_paid"))
        }

        #[getter]
        fn suggested_post_refunded(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "suggested_post_refunded"))
        }

        #[getter]
        fn video_chat_scheduled(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "video_chat_scheduled"))
        }

        #[getter]
        fn video_chat_started(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "video_chat_started"))
        }

        #[getter]
        fn video_chat_ended(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "video_chat_ended"))
        }

        #[getter]
        fn video_chat_participants_invited(&self) -> PyResult<()> {
            Err(convert::opaque(
                "Message",
                "video_chat_participants_invited",
            ))
        }

        #[getter]
        fn web_app_data(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "web_app_data"))
        }

        #[getter]
        fn reply_markup<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::REPLY_MARKUP,
                |m| m.reply_markup.as_ref(),
                PyInlineKeyboardMarkup,
            )
        }

        #[getter]
        fn rich_message(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "rich_message"))
        }

        #[getter]
        fn receiver_user<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.obj(
                py,
                F::RECEIVER_USER,
                |m| match cold_get(&m.cold, F::RECEIVER_USER) {
                    Some(C::ReceiverUser(v)) => Some(&**v),
                    _ => None,
                },
                PyUser,
            )
        }

        #[getter]
        fn ephemeral_message_id(&self) -> Option<i64> {
            match cold_get(&self.0.data().cold, F::EPHEMERAL_MESSAGE_ID) {
                Some(C::EphemeralMessageId(v)) => Some(*v),
                _ => None,
            }
        }

        #[getter]
        fn community_chat_added(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "community_chat_added"))
        }

        #[getter]
        fn community_chat_removed(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "community_chat_removed"))
        }

        #[getter]
        fn community_chat_joined(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "community_chat_joined"))
        }

        #[getter]
        fn widget(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "widget"))
        }

        #[getter]
        fn paid_messages_waived(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "paid_messages_waived"))
        }

        #[getter]
        fn ton_wallet_transfer(&self) -> PyResult<()> {
            Err(convert::opaque("Message", "ton_wallet_transfer"))
        }
    }
);
