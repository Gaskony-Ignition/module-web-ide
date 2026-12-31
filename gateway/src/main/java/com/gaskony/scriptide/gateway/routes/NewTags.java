package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.ExactNumbers.isOther;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.byName;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.fetch;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.holdsUnjudgedValue;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.ignoringCase;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.isUnjudged;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.named;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.parse;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.parseObject;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.config.Property;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;
import com.inductiveautomation.ignition.common.model.values.QualityCode;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.config.TagConfigurationModel;
import com.inductiveautomation.ignition.common.tags.config.TagPropertyDirectory;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.lang.reflect.Array;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Date;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/**
 * The values a create or an import gives tags with no data type named for them, such as a new UDT instance's own
 * value for a member. The platform answers Good whatever it makes of them. They are judged before the write where a
 * definition on the gateway says what they are ({@link #rangeProblem}), and compared with what the gateway holds and
 * reads after it ({@link #checkKept}).
 */
final class NewTags {

    private static final Logger logger = LoggerFactory.getLogger(NewTags.class);

    static final String TYPES = "_types_";

    /** What a tag's configuration says besides its own settings and value. */
    private static final Set<String> STRUCTURE = Set.of("name", "tagType", "typeId", "tags", "value");

    /** A top-level tag of the document and the folder it goes in; {@code json} is the document's own object. */
    record Top(TagPath parent, JsonObject json) {
    }

    /**
     * A top-level tag of the document, without the values the write leaves out. {@code renamed}: another tag has its
     * name and the policy is Rename, so this one gets a new name.
     */
    private record Tag(TagPath parent, JsonObject json, boolean renamed) {
    }

    /** A value to look for on the gateway. {@code stored}: the tag's configuration has it as it was sent. */
    private record Value(String path, String at, JsonElement sent, boolean stored) {
    }

    /** What a member was given and does not have of its own; {@code settings} are its properties. */
    private record Left(String path, String at, JsonObject settings) {
    }

    private final TagProvider provider;
    private final TagPath base;
    private final List<Tag> tags;
    private final boolean skips;
    /** The tags of the document that were there already, by path; a folder that was there takes in what is new. */
    private final Map<String, String> there = new LinkedHashMap<>();
    /** How many the document has to make: an instance or a definition counts as one. */
    private int newTags;
    private boolean namesThose;

    private NewTags(TagProvider provider, TagPath base, List<Tag> tags, boolean skips) {
        this.provider = provider;
        this.base = base;
        this.tags = tags;
        this.skips = skips;
    }

    // ---- before the write ------------------------------------------------------------------------------------------

    /**
     * What is wrong with a number in this document that a whole-number tag or parameter cannot hold; {@code null}
     * when nothing is, or when nothing says yet what type it is for.
     */
    static String rangeProblem(TagProvider provider, TagPath base, String document, CollisionPolicy policy) {
        JsonObject config = parseObject(document);
        // A definition in the same document can change what the one on the gateway says.
        if (config != null && provider != null && holdsUnjudgedValue(config) && !definesTypes(config)) {
            try {
                Definitions definitions = new Definitions(provider, policy);
                config = definitions.fillIn(config, base);
                if (definitions.problem != null) {
                    return definitions.problem;
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (Exception e) {
                // Not a refusal: what the gateway holds is compared with what was sent after the write.
                logger.debug("Could not read the UDT definitions for tags under '{}': {}", base, e.toString());
            }
        }
        return config == null ? null : TagRouteHandler.newTagsRangeProblem(config);
    }

    /**
     * The document as it is about to be sent. Read before the write: with Abort and Ignore, what a tag that is there
     * already holds is not what was sent, and afterwards nothing tells the two apart.
     */
    static NewTags of(TagProvider provider, TagPath base, JsonObject document, CollisionPolicy policy) {
        List<Tag> tags = new ArrayList<>();
        List<Top> tops = document == null ? List.of() : tops(base, document);
        Map<String, JsonObject> held = Map.of();
        if (policy != CollisionPolicy.Overwrite && policy != CollisionPolicy.MergeOverwrite) {
            try {
                held = stored(provider, tops.stream().map(NewTags::path).filter(Objects::nonNull).toList());
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (Exception e) {
                // Taken for new.
                logger.debug("Could not read what is under '{}' before writing there: {}", base, e.toString());
            }
        }
        NewTags out = new NewTags(provider, base, tags, policy == CollisionPolicy.Ignore);
        Set<String> seen = new HashSet<>();
        for (Top top : tops) {
            TagPath path = path(top);
            JsonObject there = path == null ? null : held.get(key(path));
            boolean renamed = policy == CollisionPolicy.Rename && path != null && (!seen.add(key(path)) || there != null);
            tags.add(new Tag(top.parent(), renamed ? top.json() : withoutHeld(top.json(), there, policy == CollisionPolicy.Abort), renamed));
            if (path != null) {
                out.sortOut(top.json(), there, path.toStringFull(),
                    top.parent().equals(base) ? path.getItemName() : TYPES + "/" + path.getItemName());
            }
        }
        return out;
    }

    /** Have the answer name the tags that were there already, as an import with Abort must. */
    NewTags namingThose(boolean names) {
        namesThose = names;
        return this;
    }

    private void sortOut(JsonObject tag, JsonObject held, String path, String at) {
        boolean folder = isFolder(named(tag));
        if (held != null && !(folder && isFolder(held))) {
            there.put(path, at);
            return;
        }
        newTags += held == null ? 1 : 0;
        Map<String, JsonObject> inside = held == null ? Map.of() : byName(held);
        for (JsonObject child : folder ? children(named(tag)) : List.<JsonObject>of()) {
            String name = nameIn(named(child));
            if (name != null) {
                sortOut(child, inside.get(lower(name)), path + "/" + name, at + "/" + name);
            }
        }
    }

    private static boolean isFolder(JsonObject tag) {
        return "Folder".equalsIgnoreCase(text(tag.get("tagType")));
    }

    /**
     * The document's tags: those of an export's {@code tags} list, or the one it is. The platform merges a provider's
     * {@code _types_} into its own whatever the policy, so the definitions and folders in it count as the tags here.
     * One that comes to the provider's root on its own, or in a folder with nothing else, goes in there as well.
     */
    static List<Top> tops(TagPath base, JsonObject document) {
        JsonObject root = named(document);
        List<Top> out = new ArrayList<>();
        for (JsonObject tag : isTag(root) ? List.of(document) : children(root)) {
            boolean atRoot = base.toStringPartial().isEmpty();
            if (atRoot && isTypes(tag)) {
                TagPath types = childPath(base, TYPES);
                children(named(tag)).forEach(each -> out.add(new Top(types, each)));
            } else {
                out.add(new Top(atRoot && isOnlyTypes(tag) ? childPath(base, TYPES) : base, tag));
            }
        }
        return out;
    }

    /** Not the list that holds an export's tags, which for a whole provider has a type and an empty name. */
    private static boolean isTag(JsonObject root) {
        return root.has("name") && !"Provider".equals(text(root.get("tagType")));
    }

    /** Whether the document has a provider's {@code _types_} itself among its tags. */
    static boolean bringsTypes(TagPath base, JsonObject document) {
        JsonObject root = named(document);
        return base.toStringPartial().isEmpty()
            && (isTag(root) ? List.of(root) : children(root)).stream().anyMatch(NewTags::isTypes);
    }

    private static boolean isOnlyTypes(JsonObject typed) {
        JsonObject tag = named(typed);
        return "UdtType".equals(text(tag.get("tagType")))
            || !children(tag).isEmpty() && children(tag).stream().allMatch(NewTags::isOnlyTypes);
    }

    private static boolean isTypes(JsonObject tag) {
        return TYPES.equalsIgnoreCase(nameIn(named(tag)));
    }

    private static TagPath path(Top top) {
        String name = nameIn(named(top.json()));
        return name == null ? null : childPath(top.parent(), name);
    }

    static boolean isThere(TagProvider provider, TagPath path) throws Exception {
        return config(fetch(provider, path, false, true)) != null;
    }

    /** {@code tag} with nothing but the names of those of its tags that {@code held} has. */
    private static JsonObject withoutHeld(JsonObject tag, JsonObject held, boolean stops) {
        if (held == null) {
            return tag;
        }
        JsonObject out = named(tag);
        Map<String, JsonObject> there = byName(held);
        JsonArray tags = new JsonArray();
        // Abort leaves another tag than a folder as it is, whatever more the document has for it. Ignore adds the members
        // that only the document's definition has.
        if (!stops || isFolder(out) && isFolder(held)) {
            children(out).forEach(each -> tags.add(withoutHeld(each, there.get(lower(nameIn(each))), stops)));
        }
        out.entrySet().removeIf(each -> !STRUCTURE.contains(each.getKey()));
        out.remove("value");
        out.add("tags", tags);
        return out;
    }

    private static boolean definesTypes(JsonObject typed) {
        JsonObject tag = named(typed);
        return "UdtType".equals(text(tag.get("tagType"))) || children(tag).stream().anyMatch(NewTags::definesTypes);
    }

    // ---- after the write -------------------------------------------------------------------------------------------

    /** Add what the gateway did not keep to the write's answer; the write itself has happened. */
    void checkKept(JsonObject result, List<QualityCode> codes) {
        if (tags.isEmpty()) {
            return;
        }
        boolean stopped = namesThose && !there.isEmpty();
        List<QualityCode> others = stopped ? codes.stream().filter(code -> !isAboutThose(code)).toList() : codes;
        List<String> lost = null;
        try {
            lost = notKept(others);
        } catch (Exception e) {
            if (e instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            logger.warn("Wrote tags under '{}', but reading them back failed", base, e);
            result.addProperty("warning", "Reading them back afterwards failed: " + TagRouteHandler.rootMessage(e));
        }
        if (stopped) {
            boolean restMade = lost != null && lost.isEmpty() && others.stream().allMatch(QualityCode::isGood);
            JsonArray results = new JsonArray();
            others.forEach(code -> results.add(code.toString()));
            results.add(thereAlready(restMade));
            result.add("results", results);
            result.addProperty("ok", false);
            if (newTags > 0) {
                result.addProperty("notKept", true);
            }
        }
        if (lost != null) {
            TagRouteHandler.sayNotKept(result, lost);
        }
    }

    /** The platform's own refusal of a tag that was there: "Tag '[default]a/b' already exists, and ...". */
    private boolean isAboutThose(QualityCode code) {
        String said = code.isGood() ? null : code.getDiagnosticMessage();
        return said != null && said.contains("already exists") && there.keySet().stream()
            .anyMatch(path -> said.contains("'" + path + "'") || said.contains("'" + path.substring(path.indexOf(']') + 1) + "'"));
    }

    private String thereAlready(boolean restMade) {
        boolean one = there.size() == 1;
        int more = there.size() - MAX_NAMED;
        return there.values().stream().limit(MAX_NAMED).map(at -> "'" + at + "'").collect(Collectors.joining(", "))
            + (more > 0 ? " and " + more + " more" : "")
            + (one ? " was there already and was not imported" : " were there already and were not imported")
            + (newTags == 0 ? "; nothing was made" : restMade ? "; everything else in the file was made" : "");
    }

    private static final int MAX_NAMED = 3;

    private List<String> notKept(List<QualityCode> codes) throws Exception {
        // Rename answers Good("folder/the new name") for each tag it renamed, in the document's order.
        List<TagPath> newPaths = codes.stream().filter(QualityCode::isGood).map(QualityCode::getDiagnosticMessage)
            .filter(Objects::nonNull).map(path -> parse("[" + base.getSource() + "]" + path)).filter(Objects::nonNull)
            .collect(Collectors.toCollection(ArrayList::new));
        // The platform names what it refused itself.
        boolean good = codes.stream().allMatch(QualityCode::isGood);
        Map<Tag, TagPath> paths = new IdentityHashMap<>();
        for (Tag tag : tags) {
            TagPath path = path(new Top(tag.parent(), tag.json()));
            TagPath renamed = path == null || !tag.renamed() ? null
                : newPaths.stream().filter(each -> isNewNameOf(path, each)).findFirst().orElse(null);
            newPaths.remove(renamed);
            if (path != null) {
                paths.put(tag, renamed == null ? path : renamed);
            }
        }
        Map<String, JsonObject> now = stored(provider, paths.values());
        List<String> out = new ArrayList<>();
        List<Value> values = new ArrayList<>();
        List<Left> left = new ArrayList<>();
        for (Tag tag : tags) {
            TagPath path = paths.get(tag);
            JsonObject stored = path == null ? null : now.get(key(path));
            if (stored != null) {
                out.addAll(TagRouteHandler.valuesNotKept(tag.json(), stored, path.getItemName(), skips));
                collect(tag.json(), stored, path.toStringFull(), path.getItemName(), false, good, out, values, left);
            } else if (path != null && good) {
                out.add(notMade(path.getItemName()));
            }
        }
        out.addAll(notInherited(left));
        out.addAll(misread(values));
        return out;
    }

    /** The settings left out that are not what the member has from its definition, or by default, anyway. */
    private List<String> notInherited(List<Left> left) throws Exception {
        Map<String, JsonObject> inherited = new HashMap<>();
        for (TagConfigurationModel model : TagRouteHandler.fetchAll(provider,
                left.stream().map(each -> parse(each.path())).toList(), false, false)) {
            inherited.put(key(model.getPath()), TagRouteHandler.inheritedJson(model.getPath(), model));
        }
        List<String> out = new ArrayList<>();
        for (Left each : left) {
            JsonObject has = inherited.getOrDefault(lower(each.path()), new JsonObject());
            List<String> missing = each.settings().entrySet().stream()
                .filter(setting -> !isCovered(setting.getValue(), has.has(setting.getKey()) ? has.get(setting.getKey())
                    : byDefault(setting.getKey())))
                .map(Map.Entry::getKey).toList();
            if (!missing.isEmpty()) {
                out.add(String.join(", ", missing) + ": not kept for '" + each.at() + "', which goes by its UDT definition");
            }
        }
        return out;
    }

    private static JsonElement byDefault(String key) {
        Property<?> property = TagPropertyDirectory.getInstance().locate(key);
        return TagRouteHandler.plain(property == null ? null : property.getDefaultValue());
    }

    /** Whether {@code has} says all that {@code sent} does; an XML file has every value as text. */
    private static boolean isCovered(JsonElement sent, JsonElement has) {
        if (sent instanceof JsonObject mine && has instanceof JsonObject theirs) {
            return mine.entrySet().stream().allMatch(each -> theirs.has(each.getKey())
                && isCovered(each.getValue(), theirs.get(each.getKey())));
        }
        return sent instanceof JsonPrimitive mine && has instanceof JsonPrimitive theirs
            && mine.getAsString().equals(theirs.getAsString()) || HandlerSupport.sameJson(sent, has);
    }

    /** The platform's new name differs in a number: Pump becomes Pump 1, and Pump2 becomes Pump3. */
    private static boolean isNewNameOf(TagPath path, TagPath renamed) {
        return key(path.getParentPath()).equals(key(renamed.getParentPath()))
            && withoutNumbers(path).equals(withoutNumbers(renamed));
    }

    private static String withoutNumbers(TagPath path) {
        return lower(path.getItemName()).replaceAll("[0-9 ]", "");
    }

    private static String notMade(String at) {
        return "'" + at + "' was not made: the gateway does not have it";
    }

    /**
     * The values that the comparison of the two configurations does not settle, and what else is missing.
     * {@code inside}: the tag is part of a UDT, so what it leaves out it inherits.
     */
    private void collect(JsonObject typed, JsonObject stored, String path, String at, boolean inside, boolean good,
                         List<String> missing, List<Value> out, List<Left> left) {
        JsonObject tag = named(typed);
        JsonElement sent = tag.get("value");
        JsonElement kept = stored.get("value");
        if (sent != null && !sent.isJsonNull()) {
            // With another value stored, or none, valuesNotKept has said so.
            if (kept == null ? inside && (skips || !sent.isJsonObject())
                : !sent.isJsonObject() && isUnjudged(tag) && !kept.isJsonNull() && !isOther(sent, kept)) {
                out.add(new Value(path, at, sent, kept != null));
            }
        }
        if (skips && inside) {
            JsonObject settings = new JsonObject();
            tag.entrySet().stream().filter(each -> !STRUCTURE.contains(each.getKey()) && !each.getValue().isJsonNull()
                && !stored.has(each.getKey())).forEach(each -> settings.add(each.getKey(), each.getValue()));
            if (settings.size() > 0) {
                left.add(new Left(path, at, settings));
            }
        }
        boolean part = inside || "UdtInstance".equals(text(stored.get("tagType"))) || text(stored.get("typeId")) != null;
        Map<String, JsonObject> now = byName(stored);
        for (JsonObject child : children(tag)) {
            String name = nameIn(child);
            JsonObject there = now.get(lower(name));
            if (there != null) {
                collect(child, there, path + "/" + name, at + "/" + name, part, good, missing, out, left);
            } else if (name != null && good) {
                missing.add(notMade(at + "/" + name));
            }
        }
    }

    /**
     * Those the tag does not have: the platform stores 3.0E9 in a member whose Int4 comes from a UDT parameter, and
     * reads 0. The type is what the running tag says it is.
     */
    private List<String> misread(List<Value> values) throws Exception {
        if (values.isEmpty()) {
            return List.of();
        }
        List<TagPath> paths = new ArrayList<>();
        values.forEach(each -> paths.add(parse(each.path() + ".DataType")));
        values.forEach(each -> paths.add(parse(each.path())));
        List<QualifiedValue> read = provider.readAsync(paths, SecurityContext.systemContext())
            .get(TagRouteHandler.TIMEOUT_SECONDS, TimeUnit.SECONDS);
        List<String> out = new ArrayList<>();
        for (int i = 0; i < values.size(); i++) {
            Value value = values.get(i);
            String type = TagRouteHandler.goodText(read.get(i));
            QualifiedValue reading = read.get(values.size() + i);
            TagRouteHandler.Range range = type == null ? null : TagRouteHandler.wholeRange(type, value.sent());
            JsonPrimitive misfit = range == null ? null : TagRouteHandler.misfit(value.sent(), range);
            if (misfit != null) {
                out.add(TagRouteHandler.brief(misfit) + " was not kept: '" + value.at() + "' is " + type + ", which holds whole numbers from "
                    + range.min() + " to " + range.max());
            } else if (skips && !value.stored() ? isDifferent(value.sent(), json(reading.getValue()))
                    && !isTheDefinitions(value)
                : reading.getQuality().isGood() && (type == null || !value.stored()
                    ? isOtherPlain(value.sent(), TagRouteHandler.plain(reading.getValue()))
                    : ExactNumbers.isBeyondDouble(value.sent()) && isOther(value.sent(), json(reading.getValue())))) {
                // A parameter that names no data type, such as Double, or a value left out. A UDT definition's own
                // member has no reading.
                JsonElement now = json(reading.getValue());
                out.add(TagRouteHandler.brief(value.sent()) + " was not kept: the gateway reads "
                    + (now.isJsonNull() ? "no value" : TagRouteHandler.brief(now)) + " for '" + value.at() + "'");
            }
        }
        return out;
    }

    /** A table has no reading to compare; its text in the configuration has. */
    private boolean isTheDefinitions(Value value) throws Exception {
        if (!(value.sent() instanceof JsonObject) && !(value.sent() instanceof JsonPrimitive text && text.isString())) {
            return false;
        }
        TagPath path = parse(value.path());
        JsonElement has = TagRouteHandler.inheritedJson(path, fetch(provider, path, false, false)).get("value");
        return has != null && HandlerSupport.sameJson(asJson(value.sent()), asJson(has));
    }

    private static JsonElement asJson(JsonElement value) {
        JsonElement read = value instanceof JsonPrimitive text && text.isString() ? parsed(text.getAsString()) : value;
        return read instanceof JsonObject ? read : value;
    }

    private static boolean isOtherPlain(JsonElement sent, JsonElement read) {
        return isOther(sent, read) || sent instanceof JsonPrimitive mine && read instanceof JsonPrimitive theirs
            && (mine.isString() && theirs.isString() || mine.isBoolean() && theirs.isBoolean()) && !mine.equals(theirs);
    }

    /** Whether a value that is not in the tag's configuration is other than what the tag has without it. */
    private static boolean isDifferent(JsonElement sent, JsonElement read) {
        if (read.isJsonNull() || sent.isJsonNull()) {
            return read.isJsonNull() != sent.isJsonNull();
        }
        if (sent instanceof JsonArray mine && read instanceof JsonArray theirs) {
            boolean different = mine.size() != theirs.size();
            for (int i = 0; i < mine.size() && !different; i++) {
                different = isDifferent(mine.get(i), theirs.get(i));
            }
            return different;
        }
        if (!(sent instanceof JsonPrimitive mine) || !(read instanceof JsonPrimitive theirs)) {
            // A Document reads as its own JSON text.
            return !(read instanceof JsonPrimitive text) || !HandlerSupport.sameJson(sent, parsed(text.getAsString()));
        }
        return theirs.isNumber() && !mine.isBoolean() ? isOther(mine, theirs) || !isNumber(mine)
            : !mine.getAsString().equalsIgnoreCase(theirs.getAsString());
    }

    private static boolean isNumber(JsonPrimitive value) {
        try {
            value.getAsBigDecimal();
            return true;
        } catch (NumberFormatException e) {
            return false;
        }
    }

    private static JsonElement parsed(String text) {
        try {
            return JsonParser.parseString(text);
        } catch (JsonParseException e) {
            return JsonNull.INSTANCE;
        }
    }

    /** A reading as a configuration writes it: an array as a list, a date as its milliseconds. */
    private static JsonElement json(Object value) {
        if (value != null && value.getClass().isArray()) {
            JsonArray out = new JsonArray();
            for (int i = 0; i < Array.getLength(value); i++) {
                out.add(json(Array.get(value, i)));
            }
            return out;
        }
        return TagRouteHandler.plain(value instanceof Date date ? date.getTime() : value);
    }

    // ---- shared ---------------------------------------------------------------------------------------------------

    private static String lower(String name) {
        return name == null ? null : name.toLowerCase(Locale.ROOT);
    }

    private static String key(TagPath path) {
        return lower(path.toStringFull());
    }

    static TagPath childPath(TagPath parent, String name) {
        return parse(parent.toStringFull() + (parent.toStringPartial().isEmpty() ? "" : "/") + name);
    }

    /** The tags' own configurations with everything under them, by {@link #key}; without those that are not there. */
    private static Map<String, JsonObject> stored(TagProvider provider, Collection<TagPath> paths) throws Exception {
        Map<String, JsonObject> out = new HashMap<>();
        for (TagConfigurationModel model : TagRouteHandler.fetchAll(provider, paths, true, true)) {
            JsonObject config = config(model);
            if (config != null) {
                out.put(key(model.getPath()), config);
            }
        }
        return out;
    }

    private static JsonObject config(TagConfigurationModel model) throws Exception {
        String json = model == null ? null : TagRouteHandler.toJson(model);
        return json == null || TagRouteHandler.isUnknown(json) ? null : parseObject(json);
    }

    static String text(JsonElement element) {
        return element instanceof JsonPrimitive primitive ? primitive.getAsString() : null;
    }

    /** Fills in, for the check only, the data types that the UDT definitions on the gateway give an instance's values. */
    private static final class Definitions {
        private static final Pattern PARAMETER = Pattern.compile("\\{([^{}]+)}");
        private final TagProvider provider;
        private final CollisionPolicy policy;
        private final Map<String, JsonObject> read = new HashMap<>();
        /** The first value found that only its type, known here, shows to be one the platform would drop. */
        private String problem;

        Definitions(TagProvider provider, CollisionPolicy policy) {
            this.provider = provider;
            this.policy = policy;
        }

        JsonObject fillIn(JsonObject document, TagPath base) throws Exception {
            JsonObject root = named(document);
            return isTag(root) ? tag(root, base, null, null) : withChildren(root, base, null, null);
        }

        private JsonObject withChildren(JsonObject tag, TagPath at, TagPath definition, JsonObject parameters)
                throws Exception {
            JsonArray tags = new JsonArray();
            for (JsonObject child : children(tag)) {
                tags.add(tag(named(child), at, definition, parameters));
            }
            tag.add("tags", tags);
            return tag;
        }

        /**
         * {@code within}: the definition's tag that the parent is made from, or null. {@code parameters}: those of the
         * instance it is directly in, or null when they are not known, as those of an instance inside another are not.
         */
        private JsonObject tag(JsonObject tag, TagPath parent, TagPath within, JsonObject parameters) throws Exception {
            String name = nameIn(tag);
            TagPath at = name == null ? null : childPath(parent, name);
            if (at == null || !holdsUnjudgedValue(tag)) {
                return tag;
            }
            TagPath definition = within == null ? null : childPath(within, name);
            JsonObject given = "Folder".equals(text(tag.get("tagType"))) ? parameters : null;
            String typeId = text(tag.get("typeId"));
            if (definition == null && typeId != null && !typeId.isEmpty() && isMadeAnew(at)) {
                String own = "[" + at.getSource() + "]";
                String type = typeId.startsWith(own) ? typeId.substring(own.length()) : typeId;
                definition = parse(own + (type.startsWith("_types_/") ? "" : "_types_/") + type);
                given = parameters(tag, definition);
            }
            if (definition != null && isUnjudged(tag) && read(definition).has("tagType")) {
                String type = dataType(tag.get("dataType") instanceof JsonObject binding ? binding
                    : read(definition).get("dataType"), parameters);
                if (type != null) {
                    tag.addProperty("dataType", type);
                    String plus = TagRouteHandler.plusProblem(type, tag.get("value"));
                    problem = problem != null || plus == null ? problem : "tag \"" + name + "\", " + plus;
                }
            }
            return withChildren(tag, at, definition, given);
        }

        /** Whether the write makes it from the document alone: what is there already can have data types of its own. */
        private boolean isMadeAnew(TagPath at) throws Exception {
            return policy == CollisionPolicy.Overwrite || policy == CollisionPolicy.Rename || !isThere(provider, at);
        }

        /** The instance's own parameters, and the definition's for those it does not give. */
        private JsonObject parameters(JsonObject instance, TagPath definition) throws Exception {
            JsonObject out = instance.get("parameters") instanceof JsonObject own ? own.deepCopy() : new JsonObject();
            if (read(definition).get("parameters") instanceof JsonObject defaults) {
                for (var each : defaults.entrySet()) {
                    if (ignoringCase(out, each.getKey()) == null) {
                        out.add(each.getKey(), each.getValue());
                    }
                }
            }
            return out;
        }

        /** The definition's tag with what it inherits itself; empty when there is none. */
        private JsonObject read(TagPath path) throws Exception {
            JsonObject known = path == null ? new JsonObject() : read.get(path.toStringFull());
            if (known == null) {
                TagConfigurationModel model = fetch(provider, path, false, false);
                JsonObject config = config(model);
                known = config == null ? new JsonObject()
                    : TagRouteHandler.merge(TagRouteHandler.inheritedJson(path, model), config);
                read.put(path.toStringFull(), known);
            }
            return known;
        }

        /** The named type, or the one a binding comes to with the instance's parameters; null when not known. */
        private static String dataType(JsonElement dataType, JsonObject parameters) {
            if (!(dataType instanceof JsonObject binding)) {
                return TagRouteHandler.isUnnamed(dataType) ? "Int4" : text(dataType);
            }
            String pattern = text(binding.get("binding"));
            if (pattern == null || parameters == null) {
                return null;
            }
            StringBuilder out = new StringBuilder();
            Matcher names = PARAMETER.matcher(pattern);
            while (names.find()) {
                // The platform keeps no text for one with another data type, or with none.
                if (!(ignoringCase(parameters, names.group(1)) instanceof JsonObject parameter)
                    || !"String".equalsIgnoreCase(text(parameter.get("dataType"))) || text(parameter.get("value")) == null) {
                    return null;
                }
                names.appendReplacement(out, Matcher.quoteReplacement(text(parameter.get("value"))));
            }
            String type = names.appendTail(out).toString();
            // The platform reads it whatever its case. Any other name is left to the comparison after the write.
            return TagRouteHandler.WHOLE_NUMBERS.keySet().stream().filter(type::equalsIgnoreCase).findFirst().orElse(null);
        }
    }
}
