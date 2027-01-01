package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.byName;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.tags.config.TagConfigurationModel;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.IntStream;
import java.util.stream.Stream;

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

    /** Whether writing {@code typed} can change a data type in {@code was}; that it does not is certain. */
    static boolean canRetype(JsonObject was, JsonObject typed, boolean merges) {
        JsonObject tag = TagRouteHandler.named(typed);
        for (String key : List.of("dataType", "typeId", "parameters")) {
            boolean isGiven = tag.has(key) || !merges;
            if (isGiven && !same(was.get(key), tag.get(key)) && (!"parameters".equals(key) || bindsTypes(was) || bindsTypes(tag))) {
                return true;
            }
        }
        Map<String, JsonObject> before = byName(was);
        return children(tag).stream().anyMatch(each -> {
            JsonObject old = before.get(String.valueOf(nameIn(TagRouteHandler.named(each))).toLowerCase(Locale.ROOT));
            return old != null && canRetype(old, each, merges);
        });
    }

    private static boolean bindsTypes(JsonObject typed) {
        JsonObject tag = TagRouteHandler.named(typed);
        return tag.get("dataType") instanceof JsonObject || children(tag).stream().anyMatch(OwnValues::bindsTypes);
    }

    private static boolean same(JsonElement mine, JsonElement theirs) {
        return mine == null ? theirs == null : theirs != null && HandlerSupport.sameJson(mine, theirs);
    }

    /**
     * One sentence for each that is another value now and that its data type cannot hold, unless somebody wrote it after
     * {@code since}. That the two differ is not enough: a script may be counting there.
     *
     * @param names of the members that can have changed, {@code null} for all
     */
    static List<String> changed(TagProvider provider, Map<String, JsonElement> before, Set<String> names, long since) throws Exception {
        List<String> paths = before.keySet().stream()
            .filter(path -> names == null || names.contains(path.substring(path.lastIndexOf('/') + 1).toLowerCase(Locale.ROOT))).toList();
        Readings types = Readings.of(provider, paths.stream().map(path -> path + ".DataType").toList());
        List<String> lost = paths.stream().filter(path -> types.text(path + ".DataType") != null
            && !holds(types.text(path + ".DataType"), before.get(path))).toList();
        Readings read = Readings.of(provider, lost.stream().flatMap(path -> Stream.of(path, path + ".ValueSource")).toList());
        Map<String, JsonElement> stored = new HashMap<>();
        // One that is disabled, or in a definition, has no reading.
        for (TagConfigurationModel model : TagRouteHandler.fetchAll(provider,
                lost.stream().filter(path -> read.value(path) == null).map(TagRouteHandler::parse).toList(), false, true)) {
            JsonObject config = NewTags.config(model);
            if (config != null) {
                stored.put(model.getPath().toStringFull().toLowerCase(Locale.ROOT), config.has("value") ? config.get("value") : JsonNull.INSTANCE);
            }
        }
        Map<String, String> found = new LinkedHashMap<>();
        for (String path : lost) {
            JsonElement has = read.value(path) != null ? read.value(path) : stored.get(path.toLowerCase(Locale.ROOT));
            String source = read.text(path + ".ValueSource");
            if (has != null && (source == null || "memory".equalsIgnoreCase(source)) && !isSame(before.get(path), has)) {
                found.put(path, "'" + path.substring(path.indexOf(']') + 1) + "' had " + TagRouteHandler.brief(before.get(path))
                    + " of its own, which " + types.text(path + ".DataType") + " does not hold, and has "
                    + (has.isJsonNull() ? "no value" : NewTags.isTable(has) ? "a table" : TagRouteHandler.brief(has)) + " now");
            }
        }
        found.keySet().removeAll(NewTags.writtenSince(provider, found.keySet(), since));
        return new ArrayList<>(found.values());
    }

    /** Whether a tag of this type can have this value; 5 is not true, and 16777217 is no Float4. */
    static boolean holds(String type, JsonElement value) {
        if (value instanceof JsonPrimitive one && !one.isString() && !one.isBoolean()) {
            BigDecimal number = one.getAsBigDecimal();
            if (type.toLowerCase(Locale.ROOT).matches("float[48]") && number.stripTrailingZeros().scale() <= 0) {
                double kept = "Float4".equalsIgnoreCase(type) ? number.floatValue() : number.doubleValue();
                return !Double.isInfinite(kept) && new BigDecimal(kept).compareTo(number) == 0;
            }
        }
        if (NewTags.isTable(value)) {
            // Another type has its size as text at most; but a Document has the table in it.
            return Set.of("dataset", "document").contains(type.toLowerCase(Locale.ROOT));
        }
        if (Set.of("string", "text", "document").contains(type.toLowerCase(Locale.ROOT))) {
            // Of a list it keeps the first, and a Document has {} for a text.
            return !(value instanceof JsonArray) && !("Document".equalsIgnoreCase(type) && value instanceof JsonPrimitive text && text.isString());
        }
        if ("Boolean".equalsIgnoreCase(type) && value instanceof JsonPrimitive text && ValueTypes.isNumber(text.getAsString())) {
            return ValueTypes.asBoolean(text) != null;
        }
        // 5 that is now [5] is there still.
        boolean isOne = value instanceof JsonPrimitive && type.toLowerCase(Locale.ROOT).endsWith("array");
        return ValueTypes.problem(isOne ? type.substring(0, type.length() - "array".length()) : type, value, true) == null;
    }

    private static boolean isSame(JsonElement was, JsonElement now) {
        if (was instanceof JsonArray list && list.size() == 1 && now instanceof JsonPrimitive) {
            return isSame(list.get(0), now);
        }
        if (was instanceof JsonPrimitive text && text.isString() && !(now instanceof JsonPrimitive)
            && HandlerSupport.sameJson(NewTags.parsed(text.getAsString()), now)) {
            // The text of a document that is a Document now.
            return true;
        }
        if (was instanceof JsonPrimitive && now instanceof JsonArray list && list.size() == 1) {
            return isSame(was, list.get(0));
        }
        if (was instanceof JsonArray mine && now instanceof JsonArray theirs && mine.size() == theirs.size()) {
            return IntStream.range(0, mine.size()).allMatch(i -> isSame(mine.get(i), theirs.get(i)));
        }
        if (was instanceof JsonPrimitive mine && now instanceof JsonPrimitive theirs && !mine.isBoolean() && !theirs.isBoolean()) {
            try {
                return mine.getAsString().equals(theirs.getAsString()) || mine.getAsBigDecimal().compareTo(theirs.getAsBigDecimal()) == 0;
            } catch (NumberFormatException e) {
                // Infinity is no number to compare.
                return !theirs.getAsString().endsWith("Infinity") && (ValueTypes.isConverted(theirs, mine) || ValueTypes.isConverted(mine, theirs));
            }
        }
        if (now instanceof JsonPrimitive is && is.isBoolean() && was instanceof JsonPrimitive old
            && (!old.isString() || ValueTypes.isNumber(old.getAsString()))) {
            return is.equals(ValueTypes.asBoolean(old) == null ? null : new JsonPrimitive(ValueTypes.asBoolean(old)));
        }
        return HandlerSupport.sameJson(was, now) || ValueTypes.isConverted(was, now);
    }
}
