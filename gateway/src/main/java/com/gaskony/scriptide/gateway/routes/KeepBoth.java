package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.ignoringCase;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.browsing.BrowseFilter;
import com.inductiveautomation.ignition.common.tags.browsing.NodeDescription;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * A write with the Rename policy. Every tag of the document whose name is taken gets its new name here, in the document,
 * and the platform then finds nothing taken. Its own renaming cannot be relied on: an import makes an empty folder and
 * puts what was in it in the old one, can give one new name to two numbered instances, and leaves an instance with the
 * old definition when the document's own got a new name.
 */
final class KeepBoth {

    private static final Pattern NUMBERED = Pattern.compile("(.*?)(\\d{1,9})");
    private static final Pattern TYPE_ID = Pattern.compile("^(\\[[^]]*])?(_types_/)?", Pattern.CASE_INSENSITIVE);

    private final TagProvider provider;
    private final TagPath base;
    /** The names on the gateway, by folder; those the document wants or was given; and those it has used. */
    private final Map<String, Set<String>> taken = new HashMap<>();
    private final Set<String> wanted = new HashSet<>();
    private final Set<String> seen = new HashSet<>();
    /** For a name found taken, the last one after it that is too, so many numbered tags do not each count them all. */
    private final Map<String, String> after = new HashMap<>();
    /** The document's definitions that got a new path under {@code _types_}, in lower case, and that path. */
    private final Map<String, String> definitions = new HashMap<>();

    KeepBoth(TagProvider provider, TagPath base) {
        this.provider = provider;
        this.base = base;
    }

    /** Give every tag of the document whose name is taken a free one, in place; whether anything changed. */
    boolean rename(JsonObject document) throws Exception {
        List<NewTags.Top> tops = NewTags.tops(base, document);
        tops.forEach(top -> reserve(top.parent(), nameOf(top.json())));
        boolean changed = false;
        for (NewTags.Top top : tops) {
            String name = nameOf(top.json());
            String free = newName(top.parent(), name);
            if (free != null) {
                List<String> inside = new ArrayList<>();
                definitionsIn(top.json(), "", inside);
                moved(top.parent(), name, free, inside);
                set(top.json(), "name", free);
                changed = true;
            }
        }
        if (!definitions.isEmpty()) {
            tops.forEach(top -> followDefinitions(top.json()));
        }
        return changed;
    }

    private static String nameOf(JsonObject tag) {
        return nameIn(TagRouteHandler.named(tag));
    }

    /** The paths of the definitions in this tag, from it on: "" for itself, "/a/b" for one in a folder. */
    private static void definitionsIn(JsonObject typed, String at, List<String> out) {
        JsonObject tag = TagRouteHandler.named(typed);
        if ("UdtType".equalsIgnoreCase(NewTags.text(tag.get("tagType")))) {
            out.add(at);
        } else {
            TagRouteHandler.children(tag).forEach(each -> definitionsIn(each, at + "/" + nameOf(each), out));
        }
    }

    private void followDefinitions(JsonObject tag) {
        String moved = movedType(NewTags.text(ignoringCase(tag, "typeId")));
        if (moved != null) {
            set(tag, "typeId", moved);
        }
        TagRouteHandler.children(TagRouteHandler.named(tag)).forEach(this::followDefinitions);
    }

    /** Under the key the document spells it with: the platform reads a key whatever its case. */
    private static void set(JsonObject tag, String key, String value) {
        for (Map.Entry<String, JsonElement> entry : tag.entrySet()) {
            if (entry.getKey().equalsIgnoreCase(key)) {
                entry.setValue(new JsonPrimitive(value));
            }
        }
    }

    void reserve(TagPath parent, String name) {
        if (name != null) {
            wanted.add(key(parent, name));
        }
    }

    /**
     * The name to give a tag of the document that goes under {@code parent}; {@code null} to leave its own. The second
     * of two with one name gets one as well.
     */
    String newName(TagPath parent, String name) throws Exception {
        if (name == null || seen.add(key(parent, name)) && !isTaken(parent, name)) {
            return null;
        }
        List<String> tried = new ArrayList<>();
        String free = next(name);
        while (wanted.contains(key(parent, free)) || isTaken(parent, free)) {
            tried.add(key(parent, free));
            free = next(after.getOrDefault(key(parent, free), free));
        }
        String last = free;
        tried.forEach(each -> after.put(each, last));
        after.put(key(parent, free), free);
        reserve(parent, free);
        return free;
    }

    /** Keep the new paths of the definitions in a tag that got a new name. */
    void moved(TagPath parent, String name, String free, List<String> inside) {
        String under = parent.toStringPartial();
        if (under.toLowerCase(Locale.ROOT).startsWith(NewTags.TYPES)) {
            String in = under.substring(NewTags.TYPES.length()).replaceFirst("^/", "");
            String prefix = in.isEmpty() ? "" : in + "/";
            inside.forEach(each -> definitions.putIfAbsent((prefix + name + each).toLowerCase(Locale.ROOT), prefix + free + each));
        }
    }

    /** What a type ID becomes when the document's definition it names has a new path, or {@code null}. */
    String movedType(String typeId) {
        if (typeId == null) {
            return null;
        }
        Matcher lead = TYPE_ID.matcher(typeId);
        String front = lead.find() ? lead.group() : "";
        String now = definitions.get(typeId.substring(front.length()).toLowerCase(Locale.ROOT));
        return now == null ? null : front + now;
    }

    private boolean isTaken(TagPath parent, String name) throws Exception {
        String folder = parent.toStringFull().toLowerCase(Locale.ROOT);
        Set<String> names = taken.get(folder);
        if (names == null) {
            names = new HashSet<>();
            var results = provider.browseAsync(parent, BrowseFilter.NONE, SecurityContext.systemContext())
                .get(TagRouteHandler.TIMEOUT_SECONDS, TimeUnit.SECONDS);
            if (results != null && results.getResults() != null) {
                for (NodeDescription node : results.getResults()) {
                    names.add(node.getName().toLowerCase(Locale.ROOT));
                }
            }
            taken.put(folder, names);
        }
        return names.contains(name.toLowerCase(Locale.ROOT));
    }

    private static String key(TagPath parent, String name) {
        return (parent.toStringFull() + "/" + name).toLowerCase(Locale.ROOT);
    }

    /** As the platform counts: Area, Area 1, Area 2. */
    static String next(String name) {
        Matcher numbered = NUMBERED.matcher(name);
        return numbered.matches()
            ? numbered.group(1) + padded(Long.parseLong(numbered.group(2)) + 1, numbered.group(2).length()) : name + " 1";
    }

    private static String padded(long number, int width) {
        String digits = Long.toString(number);
        return "0".repeat(Math.max(0, width - digits.length())) + digits;
    }
}
