package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.ignoringCase;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;

import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * An import with the Rename policy. For a folder whose name is taken, the platform's import makes an empty folder with a
 * new name, puts the folder's instances and nested folders in the one that was there, and drops its other tags. So such
 * a folder gets its new name here, in the document, and the import then finds nothing taken. The platform's save does
 * rename a whole folder, but it needs every definition to come before what uses it, and a file promises no order.
 */
final class KeepBoth {

    private static final Pattern NUMBERED = Pattern.compile("(.*?)(\\d{1,9})");

    private final TagProvider provider;
    private final TagPath base;
    /** How many tags of the document want each name, and which of the names have been seen. */
    private final Map<String, Integer> wanted = new HashMap<>();
    private final Set<String> seen = new HashSet<>();
    /** The folders of UDT definitions given a new name: a type ID under the first is one under the second. */
    private final Map<String, String> definitions = new HashMap<>();

    KeepBoth(TagProvider provider, TagPath base) {
        this.provider = provider;
        this.base = base;
    }

    /** Give every folder of the document whose name is taken a free one, in place, and a tag that is in it twice. */
    void rename(JsonObject document) throws Exception {
        List<NewTags.Top> tops = NewTags.tops(base, document);
        tops.forEach(top -> reserve(top.parent(), nameIn(top.json())));
        for (NewTags.Top top : tops) {
            boolean folder = "Folder".equalsIgnoreCase(NewTags.text(ignoringCase(top.json(), "tagType")));
            String name = newName(top.parent(), nameIn(top.json()), folder, false);
            if (name != null) {
                set(top.json(), "name", name);
            }
        }
        if (!definitions.isEmpty()) {
            tops.forEach(top -> followDefinitions(top.json()));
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
            wanted.merge(key(parent, name), 1, Integer::sum);
        }
    }

    /**
     * The name to give a tag of the document that goes under {@code parent}; {@code null} to leave its own. The platform
     * renames a tag that is no folder well enough ({@code all} asks for those too), but of two with one name in the
     * document it drops the second. Two folders with one name it merges.
     */
    String newName(TagPath parent, String name, boolean folder, boolean all) throws Exception {
        if (name == null) {
            return null;
        }
        boolean again = !seen.add(key(parent, name));
        boolean ours = folder || all || wanted.getOrDefault(key(parent, name), 0) > 1;
        if (!ours || !(again && !folder || isTaken(parent, name))) {
            return null;
        }
        String free = name;
        do {
            free = next(free);
        } while (wanted.containsKey(key(parent, free)) || isTaken(parent, free));
        reserve(parent, free);
        String under = parent.toStringPartial();
        if (under.toLowerCase(Locale.ROOT).startsWith(NewTags.TYPES)) {
            String in = under.substring(NewTags.TYPES.length()).replaceFirst("^/", "");
            String prefix = in.isEmpty() ? "" : in + "/";
            definitions.put(prefix + name + "/", prefix + free + "/");
        }
        return free;
    }

    /** What a type ID becomes when the document's definition it names is in a folder with a new name, or {@code null}. */
    String movedType(String typeId) {
        if (typeId == null) {
            return null;
        }
        Matcher lead = Pattern.compile("^(\\[[^]]*])?(_types_/)?", Pattern.CASE_INSENSITIVE).matcher(typeId);
        String front = lead.find() ? lead.group() : "";
        String type = typeId.substring(front.length());
        for (Map.Entry<String, String> each : definitions.entrySet()) {
            String from = each.getKey();
            if (type.regionMatches(true, 0, from, 0, from.length())) {
                return front + each.getValue() + type.substring(from.length());
            }
        }
        return null;
    }

    private boolean isTaken(TagPath parent, String name) throws Exception {
        return NewTags.isThere(provider, NewTags.childPath(parent, name));
    }

    private static String key(TagPath parent, String name) {
        return (parent.toStringFull() + "/" + name).toLowerCase(Locale.ROOT);
    }

    /** As the platform counts: Area, Area 1, Area 2. */
    static String next(String name) {
        Matcher numbered = NUMBERED.matcher(name);
        return numbered.matches() ? numbered.group(1) + (Long.parseLong(numbered.group(2)) + 1) : name + " 1";
    }
}
