from app.gateway.mailboxes import READ_ONLY_TOOLS, safe_key

# Pinned against @usejunior/provider-gmail's own toFilesystemSafeKey, read from the installed
# package rather than inferred from its README. A wrong key does not raise: the server simply
# reports that the mailbox is not configured.


def test_the_at_sign_becomes_a_word_and_dots_become_hyphens():
    assert safe_key("pierre@example.com") == "pierre-at-example-com"


def test_case_is_folded():
    assert safe_key("Pierre.Bey@Gmail.COM") == "pierre-bey-at-gmail-com"


def test_anything_left_over_is_dropped_rather_than_replaced():
    # The trap: a plus-addressed mailbox loses the plus entirely. Replacing it with a hyphen —
    # the obvious guess — produces a key the server will never look for.
    assert safe_key("foo.bar+x@gmail.com") == "foo-barx-at-gmail-com"
    assert safe_key("a_b'c@example.com") == "abc-at-example-com"


def test_no_write_tool_is_reachable():
    # The list the model is offered. If a future version of the server renames a read tool this
    # test still passes and the tool silently disappears — but nothing dangerous appears.
    assert "send_email" not in READ_ONLY_TOOLS
    assert "delete_email" not in READ_ONLY_TOOLS
    assert "create_inbox_rule" not in READ_ONLY_TOOLS
    assert "search_emails" in READ_ONLY_TOOLS
