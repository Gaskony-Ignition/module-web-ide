package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.byName;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.IntStream;

/**
 * The values that members of UDT instances have of their own. When a definition's member gets another data type, or a
 * parameter that one is bound to another value, the platform converts them in the instances' configurations and says
 * nothing: 70000 is 0 for an Int2. They are compared before and after the write.
 */
final class OwnValues {

    static final String NOT_COMPARED = "The values that UDT instances have of their own could not be compared: some can be other ones now";

    private static final Logger logger = LoggerFactory.getLogger(OwnValues.class);

    private OwnValues() {
    }

    /** Every one in the provider, by path; definitions that build on another are in it too. */
    static Map<String, JsonElement> all(TagProvider provider, String source) throws Exception {
        JsonObject root = NewTags.config(TagRouteHandler.fetch(provider, TagRouteHandler.parse("[" + source + "]"), true, true));
        Map<String, JsonElement> out = new LinkedHashMap<>();
        if (root != null) {
            children(root).forEach(each -> add(each, "[" + source + "]" + nameIn(each), false, out));
        }
        return out;
    }

    /** The same before a write, which must not fail for it: {@code null} when they cannot be read. */
    static Map<String, JsonElement> allBefore(TagProvider provider, String source) throws InterruptedException {
        try {
            return all(provider, source);
        } catch (InterruptedException e) {
            throw e;
        } catch (Exception e) {
            logger.warn("Could not read the instances' own values in '{}'", source, e);
            return null;
        }
    }

    /** Those in this tag. */
    static Map<String, JsonElement> in(JsonObject tag, String path) {
        Map<String, JsonElement> out = new LinkedHashMap<>();
        if (tag != null) {
            add(tag, path, false, out);
        }
        return out;
    }

    private static void add(JsonObject tag, String path, boolean inside, Map<String, JsonElement> out) {
        String kind = NewTags.text(tag.get("tagType"));
        if (inside && "AtomicTag".equals(kind) && tag.has("value")) {
            out.put(path, tag.get("value"));
        }
        boolean part = inside || "UdtInstance".equals(kind) || "UdtType".equals(kind);
        children(tag).forEach(each -> add(each, path + "/" + nameIn(each), part, out));
    }

    /**
     * The names, in lower case, of the members whose data type is another one in {@code now}. {@code null} for all of
     * them, when the definition builds on another one, or an instance has other parameters.
     */
    static Set<String> retyped(JsonObject was, JsonObject now) {
        Set<String> out = new TreeSet<>();
        boolean parameters = !same(was.get("parameters"), now.get("parameters"));
        return retyped(was, now, parameters, out) ? out : null;
    }

    private static boolean retyped(JsonObject was, JsonObject now, boolean parameters, Set<String> out) {
        // An instance's members do not say which of them go by a parameter.
        if (!same(was.get("typeId"), now.get("typeId"))
            || "UdtInstance".equals(NewTags.text(now.get("tagType"))) && !same(was.get("parameters"), now.get("parameters"))) {
            return false;
        }
        JsonElement type = now.get("dataType");
        if (!same(was.get("dataType"), type) || parameters && type instanceof JsonObject) {
            out.add(String.valueOf(nameIn(now)).toLowerCase(Locale.ROOT));
        }
        Map<String, JsonObject> before = byName(was);
        boolean known = true;
        for (JsonObject child : children(now)) {
            JsonObject old = before.get(String.valueOf(nameIn(child)).toLowerCase(Locale.ROOT));
            known &= old == null || retyped(old, child, parameters, out);
        }
        return known;
    }

    private static boolean same(JsonElement mine, JsonElement theirs) {
        return mine == null ? theirs == null : theirs != null && HandlerSupport.sameJson(mine, theirs);
    }

    /**
     * One sentence for each that is another value now, unless somebody wrote it after {@code since}.
     *
     * @param names of the members that can have changed, {@code null} for all
     */
    static List<String> changed(TagProvider provider, Map<String, JsonElement> before, Map<String, JsonElement> after,
                                Set<String> names, long since) throws Exception {
        Map<String, String> found = new LinkedHashMap<>();
        Map<String, JsonElement> now = new HashMap<>(after);
        before.forEach((path, value) -> {
            JsonElement has = now.getOrDefault(path, JsonNull.INSTANCE);
            String name = path.substring(path.lastIndexOf('/') + 1).toLowerCase(Locale.ROOT);
            if ((names == null || names.contains(name)) && now.containsKey(path) && !isSame(value, has)) {
                found.put(path, "'" + path.substring(path.indexOf(']') + 1) + "' had " + TagRouteHandler.brief(value)
                    + " of its own and has " + (has.isJsonNull() ? "no value" : NewTags.isTable(has) ? "a table" : TagRouteHandler.brief(has))
                    + " now, because its data type is another one");
            }
        });
        found.keySet().removeAll(NewTags.writtenSince(provider, found.keySet(), since));
        return new ArrayList<>(found.values());
    }

    private static boolean isSame(JsonElement was, JsonElement now) {
        if (was instanceof JsonArray mine && now instanceof JsonArray theirs && mine.size() == theirs.size()) {
            return IntStream.range(0, mine.size()).allMatch(i -> isSame(mine.get(i), theirs.get(i)));
        }
        if (was instanceof JsonPrimitive mine && now instanceof JsonPrimitive theirs && !mine.isBoolean() && !theirs.isBoolean()) {
            try {
                return mine.getAsString().equals(theirs.getAsString()) || mine.getAsBigDecimal().compareTo(theirs.getAsBigDecimal()) == 0;
            } catch (NumberFormatException e) {
                return ValueTypes.isConverted(theirs, mine) || ValueTypes.isConverted(mine, theirs);
            }
        }
        return HandlerSupport.sameJson(was, now) || ValueTypes.isConverted(was, now);
    }
}
