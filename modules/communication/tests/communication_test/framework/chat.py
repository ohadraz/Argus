"""The chat platform as a mock of its port, answering as each case has it, and what it was
asked to say.

A stand-in of Argus's own port, since which platform a deployment talks in is its
root's to choose: how a line, a link or a button is spelled on one is
`chat_platform_test`'s, over that vendor's adapter, and the two together are
`apps_test.component.test_relay`'s.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import chain, count, repeat
from unittest.mock import Mock, create_autospec

from argus_testkit import Assertion
from chat_platform import ChatPlatformWrites, Line, Posted

# The platform's name, as its adapter gives it: what a reader is told Argus posted in,
# and what the incident's references are filed under.
THE_CHAT_PLATFORM = "some-chat-platform"
# The platform asking for the same message again later, which says nothing about it.
TOLD_TO_WAIT = Posted(message=None, refusal="dont care", worth_another_go=True)


def a_chat(*, posting: Sequence[Posted] = (), rewriting: Sequence[Posted] = ()) -> Mock:
    """The chat platform, answering its first posts and its first rewrites in turn as
    said. Every one after them is taken, each post under a name of its own, as a platform
    names each message it is given."""
    chat: Mock = create_autospec(ChatPlatformWrites, instance=True)
    chat.name = THE_CHAT_PLATFORM
    chat.post.side_effect = chain(
        posting, (Posted(message=f"some-message-{number}") for number in count(1)))
    chat.rewrite.side_effect = chain(rewriting, repeat(Posted(message="dont care")))

    return chat


def the_channels_posted_to(chat: Mock) -> list[str]:
    """Where each post the platform was asked for was to go, in order, whatever came of
    it."""
    return [asked.args[0] for asked in chat.post.call_args_list]


def the_lines_posted(chat: Mock) -> list[Line]:
    """What each post the platform was asked for was to say, in order."""
    return [asked.args[1] for asked in chat.post.call_args_list]


def nothing_was_posted(chat: Mock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if chat.post.called:
            raise AssertionError(f"Expected nothing said, got {chat.post.call_args_list}.")

        return True

    return assertion


def the_posts_asked_for_were(chat: Mock, channels: list[str]) -> Assertion[object]:
    """One post asked for in each of `channels`, in that order, and none
    anywhere else."""
    def assertion(_: object) -> bool:
        reached = the_channels_posted_to(chat)

        if reached != channels:
            raise AssertionError(f"Expected a post in each of {channels}, got {reached}.")

        return True

    return assertion
