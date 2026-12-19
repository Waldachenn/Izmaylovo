"""Translate live GTK widgets without recreating the window or losing edits."""
from xml.etree import ElementTree

from gi.repository import GdkPixbuf, Gio, Gtk


def load_ui(builder, path):
    data = Gio.resources_lookup_data(path, Gio.ResourceLookupFlags.NONE)
    root = ElementTree.fromstring(data.get_data())
    labels = []
    for index, obj in enumerate(root.iter("object")):
        for prop in obj.findall("property[@translatable='yes']"):
            if not prop.text:
                continue
            if not obj.get("id"):
                obj.set("id", f"i18n_{index}")
            labels.append((obj.get("id"), prop.get("name"), prop.text))
            prop.attrib.pop("translatable")
    tabs = []
    for child in root.findall(".//object[@id='stack1']/child"):
        name = child.findtext("packing/property[@name='name']")
        title = child.findtext("packing/property[@name='title']")
        if name and title:
            tabs.append((name, title))
    builder.add_from_string(ElementTree.tostring(root, encoding="unicode"))

    def translate(gettext):
        for widget, prop, text in labels:
            builder.get_object(widget).set_property(prop, gettext(text))
        stack = builder.get_object("stack1")
        for name, title in tabs:
            stack.child_set_property(stack.get_child_by_name(name), "title", gettext(title))

    return translate


def flag(language):
    return GdkPixbuf.Pixbuf.new_from_resource(
        f"/io/waldachenn/Izmaylovo/{language}.svg"
    )


def language_menu(builder, action):
    button = builder.get_object("LanguageButton")
    popover = Gtk.Popover.new(button)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=5)
    for code, label in (("en", "English"), ("ru", "Русский")):
        item = Gtk.Button(label=label, relief=Gtk.ReliefStyle.NONE)
        item.set_image(Gtk.Image.new_from_pixbuf(flag(code)))
        item.set_always_show_image(True)
        item.connect("clicked", lambda _, lang=code: (popover.popdown(), action(lang)))
        box.pack_start(item, False, False, 0)
    popover.add(box)
    box.show_all()
    button.set_popover(popover)
