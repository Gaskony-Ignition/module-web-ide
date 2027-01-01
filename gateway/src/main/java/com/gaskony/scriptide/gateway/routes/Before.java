package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.byName;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.named;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.stream.Stream;

/**
 * What is there, before the write, of the tags that a document has: their kinds, and the values that a tag may still
 * have afterwards. As one batch of readings; the whole configuration only of a tag for which those do not say it all.
 */
final class Before {

    private final TagProvider provider;
    private final String source;
    private final CollisionPolicy policy;
    private final Map<String, Map<String, JsonObject>> definitions = new HashMap<>();
    /** The tags that are there whose whole configuration {@link #of} gives. */
    private final Set<String> whole = new HashSet<>();

    /** {@code source}: the tag provider's name. */
    Before(TagProvider provider, String source, CollisionPolicy policy) {
        this.provider = provider;
        this.source = source;
        this.policy = policy;
    }

    boolean isWhole(TagPath path) {
        return whole.contains(NewTags.key(path));
    }

    /** By {@link NewTags#key}: the tags that are there, as configurations with what has been read; those in them as far as the document has them. */
    Map<String, JsonObject> of(List<NewTags.Top> tops) throws Exception {
        List<String> kinds = new ArrayList<>();
        tops.forEach(top -> addKinds(top.json(), NewTags.path(top), kinds));
        Readings read = Readings.of(provider, kinds);
        // Only an instance goes by a definition; what else can be at the path of one is a second question.
        read.add(provider, kinds.stream().filter(each -> each.endsWith(".TypeId")).map(each -> each.substring(0, each.length() - ".TypeId".length()))
            .filter(each -> !goesByType(read, each)).map(each -> each + ".TagType").toList());
        boolean writes = policy == CollisionPolicy.Overwrite || policy == CollisionPolicy.MergeOverwrite;
        Map<String, JsonObject> units = new LinkedHashMap<>();
        tops.forEach(top -> addUnits(top.json(), NewTags.path(top), read, units));
        Set<String> asWhole = new LinkedHashSet<>();
        Set<String> values = new LinkedHashSet<>();
        for (var unit : units.entrySet()) {
            String path = unit.getKey();
            boolean isType = "UdtType".equals(kind(read, path));
            if (isType || writes && isForConfiguration(unit.getValue(), read.text(path + ".TypeId")) || writes && !askValues(unit.getValue(), path, false, values)) {
                asWhole.add(path);
            }
        }
        Readings had = Readings.of(provider, values);
        // A number can read as another one than the tag has.
        had.add(provider, values.stream().filter(each -> isNumeric(had.value(each)))
            .flatMap(each -> Stream.of(SCALE, DEADBAND, DEADBAND_MODE).map(each::concat)).toList());
        Map<String, JsonObject> trees = new HashMap<>();
        for (var unit : units.entrySet()) {
            String path = unit.getKey();
            JsonObject tree = asWhole.contains(path) ? null : tree(unit.getValue(), path, read, had);
            if (tree == null) {
                asWhole.add(path);
            } else {
                trees.put(path.toLowerCase(Locale.ROOT), tree);
            }
        }
        NewTags.stored(provider, asWhole.stream().map(TagRouteHandler::parse).toList(), true).forEach((path, config) -> {
            whole.add(path);
            trees.put(path, config);
        });
        Map<String, JsonObject> out = new HashMap<>();
        for (NewTags.Top top : tops) {
            TagPath path = NewTags.path(top);
            JsonObject there = path == null ? null : withFolders(top.json(), path.toStringFull(), read, trees);
            if (there != null) {
                out.put(NewTags.key(path), there);
            }
        }
        return out;
    }

    private void addKinds(JsonObject typed, TagPath path, List<String> out) {
        if (path == null) {
            return;
        }
        JsonObject tag = named(typed);
        boolean isInstance = NewTags.isInstanceByType(tag, path.toStringFull());
        out.add(path.toStringFull() + (isInstance ? ".TypeId" : ".TagType"));
        if (NewTags.isFolder(tag)) {
            children(tag).forEach(each -> addKinds(each, nameIn(named(each)) == null ? null : NewTags.childPath(path, nameIn(named(each))), out));
        }
    }

    /** What is there, or {@code null}. */
    private static String kind(Readings read, String path) {
        return goesByType(read, path) ? "UdtInstance" : read.text(path + ".TagType");
    }

    /** Another tag than an instance has an empty one. */
    private static boolean goesByType(Readings read, String path) {
        String typeId = read.text(path + ".TypeId");
        return typeId != null && !typeId.isEmpty();
    }

    /** Those that are there and are no folder in the document. */
    private static void addUnits(JsonObject typed, TagPath path, Readings read, Map<String, JsonObject> out) {
        if (path == null || kind(read, path.toStringFull()) == null) {
            return;
        }
        JsonObject tag = named(typed);
        if (NewTags.isFolder(tag)) {
            children(tag).forEach(each -> addUnits(each, nameIn(named(each)) == null ? null : NewTags.childPath(path, nameIn(named(each))), read, out));
        } else {
            out.putIfAbsent(path.toStringFull(), tag);
        }
    }

    /** Whether the write can do more to it than give values: another definition, or other types through its parameters. */
    private boolean isForConfiguration(JsonObject tag, String typeId) throws Exception {
        if (!"UdtInstance".equals(NewTags.text(tag.get("tagType")))) {
            return false;
        }
        String given = NewTags.text(tag.get("typeId"));
        return typeId == null || given != null && !NewTags.typeName(given).equalsIgnoreCase(NewTags.typeName(typeId))
            || NewTags.hasParameters(tag) && members(typeId).values().stream().anyMatch(each -> each.get("dataType") instanceof JsonObject);
    }

    /** Add the tags in it whose values are to be read; {@code false} when readings cannot tell what they have. */
    private boolean askValues(JsonObject typed, String path, boolean inside, Set<String> out) throws Exception {
        JsonObject tag = named(typed);
        // Whether a member had a type or a source of its own only its configuration says.
        if (inside && (tag.has("dataType") || tag.has("valueSource")) || tag.get("value") instanceof JsonObject) {
            return false;
        }
        // Nor can what becomes of the value with another type, when the document gives none, be told from a reading.
        if (policy == CollisionPolicy.MergeOverwrite && tag.has("dataType") && !tag.has("value") && ValueTypes.usesValue(tag)) {
            return false;
        }
        if (tag.has("value")) {
            out.add(path);
            if (tag.has("dataType")) {
                out.add(path + ".DataType");
            }
            if (!inside || policy == CollisionPolicy.Overwrite) {
                out.add(path + ".ValueSource");
            }
        }
        for (JsonObject child : children(tag)) {
            String name = nameIn(named(child));
            if (name != null && !askValues(child, path + "/" + name, true, out)) {
                return false;
            }
        }
        if (policy == CollisionPolicy.Overwrite && "UdtInstance".equals(NewTags.text(tag.get("tagType"))) && !inside) {
            Set<String> all = new HashSet<>();
            addGiven(tag, "", all);
            for (var member : members(NewTags.text(tag.get("typeId"))).entrySet()) {
                if (!all.contains(member.getKey()) && ValueTypes.usesValue(member.getValue())) {
                    out.add(path + "/" + member.getKey());
                }
            }
        }
        return true;
    }

    /** The members that the document gives a value, by their path in lower case; one without may still have its old one. */
    private static void addGiven(JsonObject tag, String under, Set<String> out) {
        for (JsonObject child : children(tag)) {
            String name = nameIn(named(child));
            if (name != null) {
                if (named(child).has("value")) {
                    out.add((under + name).toLowerCase(Locale.ROOT));
                }
                addGiven(named(child), under + name + "/", out);
            }
        }
    }

    /** {@code null} when the readings do not say what a value was. */
    private JsonObject tree(JsonObject tag, String path, Readings kinds, Readings had) throws Exception {
        JsonObject out = new JsonObject();
        out.add("name", tag.get("name"));
        out.addProperty("tagType", kind(kinds, path));
        if (goesByType(kinds, path)) {
            out.addProperty("typeId", kinds.text(path + ".TypeId"));
        }
        if (!addValues(tag, path, had, out)) {
            return null;
        }
        if (policy == CollisionPolicy.Overwrite && "UdtInstance".equals(NewTags.text(tag.get("tagType")))) {
            Set<String> given = new HashSet<>();
            addGiven(tag, "", given);
            for (var member : members(NewTags.text(tag.get("typeId"))).entrySet()) {
                JsonElement was = given.contains(member.getKey()) ? null : had.value(path + "/" + member.getKey());
                if (!given.contains(member.getKey()) && !isStored(had, path + "/" + member.getKey())) {
                    return null;
                }
                JsonElement byDefault = member.getValue().has("value") ? member.getValue().get("value") : JsonNull.INSTANCE;
                if (was != null && !HandlerSupport.sameJson(was, byDefault)) {
                    put(out, member.getKey(), was);
                }
            }
        }
        return out;
    }

    private static void put(JsonObject tree, String path, JsonElement value) {
        JsonObject at = tree;
        for (String name : path.split("/")) {
            JsonObject next = byName(at).get(name);
            if (next == null) {
                next = new JsonObject();
                next.addProperty("name", name);
                JsonArray tags = at.get("tags") instanceof JsonArray some ? some : new JsonArray();
                tags.add(next);
                at.add("tags", tags);
            }
            at = next;
        }
        at.add("value", value);
        at.addProperty(IS_READ, true);
    }

    /** In a tag's JSON: its value is a reading, which can be up to {@link #LEAST_DEADBAND} away from the one that is stored. */
    static final String IS_READ = " isRead";
    /** What a tag has by default. */
    static final BigDecimal LEAST_DEADBAND = new BigDecimal("0.0001");

    private static final String SCALE = ".ScaleMode";
    private static final String DEADBAND = ".Deadband";
    private static final String DEADBAND_MODE = ".DeadbandMode";

    /** A number, or a list of them, to which a deadband goes as well. */
    private static boolean isNumeric(JsonElement value) {
        return value instanceof JsonArray list && !list.isEmpty() ? isNumeric(list.get(0)) : value instanceof JsonPrimitive one && one.isNumber();
    }

    /**
     * Whether what the tag reads is what it has stored, or there is no such tag. Scaling shows another number, and a deadband the last one
     * before those that differ too little from it; a value beyond an engineering limit has no good quality.
     */
    private static boolean isStored(Readings had, String path) {
        if (!isNumeric(had.value(path))) {
            return !had.isUntold(path);
        }
        String deadband = had.text(path + DEADBAND);
        return "Off".equals(had.text(path + SCALE)) && ("Off".equals(had.text(path + DEADBAND_MODE)) || "Absolute".equals(had.text(path + DEADBAND_MODE))
            && ValueTypes.isNumber(deadband) && new BigDecimal(deadband).compareTo(LEAST_DEADBAND) <= 0);
    }

    private static boolean addValues(JsonObject tag, String path, Readings had, JsonObject out) {
        if (tag.has("value")) {
            if (had.text(path + ".ValueSource") != null) {
                out.addProperty("valueSource", had.text(path + ".ValueSource"));
            }
            if (had.text(path + ".DataType") != null) {
                out.addProperty("dataType", had.text(path + ".DataType"));
            }
            if (ValueTypes.usesValue(out)) {
                if (!isStored(had, path)) {
                    return false;
                }
                if (had.value(path) != null) {
                    out.add("value", had.value(path));
                    out.addProperty(IS_READ, true);
                }
            }
        }
        JsonArray tags = new JsonArray();
        for (JsonObject child : children(tag)) {
            JsonObject member = named(child);
            String name = nameIn(member);
            if (name != null && !had.isMissing(path + "/" + name)) {
                JsonObject was = new JsonObject();
                was.addProperty("name", name);
                if (!addValues(member, path + "/" + name, had, was)) {
                    return false;
                }
                tags.add(was);
            }
        }
        if (!tags.isEmpty()) {
            out.add("tags", tags);
        }
        return true;
    }

    private static JsonObject withFolders(JsonObject typed, String path, Readings read, Map<String, JsonObject> trees) {
        if (kind(read, path) == null) {
            return null;
        }
        JsonObject tag = named(typed);
        if (!NewTags.isFolder(tag)) {
            return trees.get(path.toLowerCase(Locale.ROOT));
        }
        JsonObject out = new JsonObject();
        out.add("name", tag.get("name"));
        out.addProperty("tagType", kind(read, path));
        JsonArray tags = new JsonArray();
        for (JsonObject child : children(tag)) {
            String name = nameIn(named(child));
            JsonObject there = name == null ? null : withFolders(child, path + "/" + name, read, trees);
            if (there != null) {
                tags.add(there);
            }
        }
        out.add("tags", tags);
        return out;
    }

    // ---- definitions ----------------------------------------------------------------------------------------------

    /**
     * The members that are no folder or instance themselves, by their path in lower case, as an instance of this
     * definition has them: with what comes from the definitions it builds on and is made of.
     */
    Map<String, JsonObject> members(String typeId) throws Exception {
        String type = typeId == null ? "" : NewTags.typeName(typeId).toLowerCase(Locale.ROOT);
        Map<String, JsonObject> known = definitions.get(type);
        if (known == null) {
            known = new LinkedHashMap<>();
            // Before it is read: one that holds itself ends here.
            definitions.put(type, known);
            TagPath path = type.isEmpty() ? null : TagRouteHandler.parse("[" + source + "]" + NewTags.TYPES + "/" + type);
            JsonObject config = path == null ? null : NewTags.config(TagRouteHandler.fetch(provider, path, true, true));
            if (config != null) {
                addMembers(config, type, "", "", known);
            }
        }
        return known;
    }

    /** In a member of {@link #members}: the definition's member that its value comes from, and its path as it is spelled. */
    static final String VALUE_FROM = " valueFrom";
    static final String PATH = " path";

    private void addMembers(JsonObject tag, String type, String under, String spelled, Map<String, JsonObject> out) throws Exception {
        String typeId = NewTags.text(tag.get("typeId"));
        if (typeId != null && !typeId.isEmpty()) {
            for (var each : members(typeId).entrySet()) {
                JsonObject member = each.getValue().deepCopy();
                member.addProperty(PATH, spelled + NewTags.text(member.get(PATH)));
                out.putIfAbsent(under + each.getKey(), member);
            }
        }
        for (JsonObject child : children(tag)) {
            String at = under + String.valueOf(nameIn(child)).toLowerCase(Locale.ROOT);
            if ("AtomicTag".equals(NewTags.text(child.get("tagType")))) {
                JsonObject merged = out.containsKey(at) ? out.get(at).deepCopy() : new JsonObject();
                child.entrySet().forEach(each -> merged.add(each.getKey(), each.getValue()));
                merged.addProperty(PATH, spelled + nameIn(child));
                if (child.has("value")) {
                    merged.addProperty(VALUE_FROM, type + "/" + at);
                }
                out.put(at, merged);
            } else {
                addMembers(child, type, at + "/", spelled + nameIn(child) + "/", out);
            }
        }
    }
}
