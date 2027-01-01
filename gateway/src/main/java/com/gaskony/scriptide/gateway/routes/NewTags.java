package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.ExactNumbers.isOther;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.byName;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.fetch;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.holdsUnjudgedValue;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.ignoringCase;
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
import com.inductiveautomation.ignition.common.tags.TagUtilities;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.lang.reflect.Array;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Date;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.IntStream;
import java.util.stream.Stream;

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
    private static final Set<String> STRUCTURE = Set.of("name", "tagType", "typeId", "tags");
    /** What the platform derives, or what {@link TagRouteHandler#valuesNotKept} compares. */
    private static final Set<String> COMPARED_ELSEWHERE = Set.of("value", "defaultValue", "parameters", "dataType");
    /** The kinds of tag; a pre-8 file has other words for them. */
    private static final Set<String> KINDS = Set.of("Folder", "AtomicTag", "UdtInstance", "UdtType");

    /** A top-level tag of the document and the folder it goes in; {@code json} is the document's own object. */
    record Top(TagPath parent, JsonObject json) {
    }

    /**
     * A tag of the document that is no folder, with what is in it and without what the write leaves out; or a folder,
     * alone. {@code before}: what was there, {@code null} for nothing; {@code isWhole}: that is its configuration.
     */
    private record Tag(TagPath path, String at, JsonObject json, JsonObject before, boolean isWhole) {
    }

    /** Something to read after the write; {@code isOld}: the value from before it, which is to be gone. */
    private record Asked(String path, JsonElement sent, boolean isOld) {
    }

    /** A value that the tag's configuration has as it was sent, to read on the gateway. */
    private record Value(String path, String at, JsonElement sent, JsonElement kept) {
    }

    /** What a tag was given, its value included, and does not have of its own; {@code inside}: it is part of a UDT. */
    private record Left(String path, String at, boolean inside, JsonObject settings) {
    }

    /** A tag without the value it was sent, or still with one that it was to lose; {@code again} is what to save for it. */
    private record Stayed(String at, String said, CollisionPolicy policy, JsonObject again) {
    }

    /** What the read-back found: sentences, and what is still to compare. */
    private record Found(List<String> lost, List<Value> values, List<Left> left, Set<String> seen, Map<String, Stayed> stayed) {
        Found() {
            this(new ArrayList<>(), new ArrayList<>(), new ArrayList<>(), new HashSet<>(), new LinkedHashMap<>());
        }
    }

    private final TagProvider provider;
    private final TagPath base;
    private final List<Tag> tags;
    private final CollisionPolicy policy;
    private final boolean skips;
    private boolean isText;
    /** The tags of the document that were there already, by path; a folder that was there takes in what is new. */
    private final Map<String, String> there = new LinkedHashMap<>();
    /** How many the document has to make: an instance or a definition counts as one. */
    private int newTags;
    private boolean namesThose;
    private int nameless;
    private boolean changesTypes;
    /** Those that the readings after the write do not show to be as they were sent; {@code null} before they are read. */
    private List<Tag> open;
    /** The own values of all instances, when the document changes a data type in a definition that is there; else {@code null}. */
    private Map<String, JsonElement> owned;
    private Readings typed;
    /** The values that members have from their definition until the write. */
    private Inherited inherited;

    private NewTags(TagProvider provider, TagPath base, List<Tag> tags, CollisionPolicy policy) {
        this.provider = provider;
        this.base = base;
        this.tags = tags;
        this.policy = policy;
        this.skips = policy == CollisionPolicy.Ignore;
    }

    // ---- before the write ------------------------------------------------------------------------------------------

    /**
     * What is wrong with a number in this document that a whole-number tag or parameter cannot hold; {@code null}
     * when nothing is, or when nothing says yet what type it is for.
     */
    static String rangeProblem(TagProvider provider, TagPath base, String document, CollisionPolicy policy) {
        JsonObject config = parseObject(document);
        // A definition in the same document can change what the one on the gateway says.
        if (config != null && provider != null && isAsked(config) && !definesTypes(config)) {
            try {
                Definitions definitions = new Definitions(provider, policy);
                String problem = TagRouteHandler.newTagsRangeProblem(definitions.fillIn(config, base));
                if (problem == null) {
                    return null;
                }
                // Only now is it worth a look whether that tag is there already, and has a value at all.
                definitions.isThorough = true;
                return TagRouteHandler.newTagsRangeProblem(definitions.fillIn(config, base));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (Exception e) {
                // Not a refusal: what the gateway holds is compared with what was sent after the write.
                logger.debug("Could not read the UDT definitions for tags under '{}': {}", base, e.toString());
            }
        }
        return config == null ? null : TagRouteHandler.newTagsRangeProblem(config);
    }

    /** Whether it holds a value, and names no data type for it. */
    private static boolean isAsked(JsonObject typed) {
        JsonObject tag = named(typed);
        return !(tag.get("dataType") instanceof JsonPrimitive) && tag.has("value") && !tag.get("value").isJsonNull()
            || holdsUnjudgedValue(tag) || children(tag).stream().anyMatch(NewTags::isAsked);
    }

    /**
     * The document as it is about to be sent. Read before the write: with Abort and Ignore, what a tag that is there
     * already holds is not what was sent, and afterwards nothing tells the two apart.
     */
    static NewTags of(TagProvider provider, TagPath base, JsonObject document, CollisionPolicy policy) {
        List<Top> tops = document == null ? List.of() : tops(base, document);
        NewTags out = new NewTags(provider, base, new ArrayList<>(), policy);
        Before before = new Before(provider, base.getSource(), policy);
        Map<String, JsonObject> held = Map.of();
        boolean leaves = policy == CollisionPolicy.Abort || policy == CollisionPolicy.Ignore;
        if (policy != CollisionPolicy.Rename) {
            try {
                held = before.of(tops);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (Exception e) {
                // Taken for new.
                logger.debug("Could not read what is under '{}' before writing there: {}", base, e.toString());
            }
        }
        for (Top top : tops) {
            TagPath path = path(top);
            if (path == null) {
                out.nameless++;
            } else {
                JsonObject there = held.get(key(path));
                out.add(leaves ? withoutHeld(top.json(), there, policy == CollisionPolicy.Abort) : top.json(), there, path, path.getItemName(), before);
                out.sortOut(top.json(), there, path.toStringFull(),
                    top.parent().equals(base) ? path.getItemName() : TYPES + "/" + path.getItemName());
            }
        }
        if (!leaves && policy != CollisionPolicy.Rename && out.tags.stream().anyMatch(each -> each.before() != null && definesTypes(each.before())
                && OwnValues.canRetype(each.before(), each.json(), policy == CollisionPolicy.MergeOverwrite))) {
            try {
                out.changesTypes = true;
                JsonObject root = OwnValues.allBefore(provider, base.getSource());
                out.owned = root == null ? null : OwnValues.all(root, base.getSource());
                out.typed = OwnValues.typesIn(provider, out.owned, out.tags.stream().filter(each -> each.before() != null && definesTypes(each.before())).map(Tag::path).toList());
                out.readInherited(before, root);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        } else if (!leaves && policy != CollisionPolicy.Rename) {
            out.readInherited(before, null);
        }
        return out;
    }

    /** {@code root}: the whole provider, when a definition's data types can change. */
    private void readInherited(Before before, JsonObject root) {
        try {
            inherited = new Inherited(provider, before);
            Set<String> names = new HashSet<>();
            boolean isAll = false;
            for (Tag tag : tags) {
                if (tag.before() != null && "UdtType".equals(text(tag.before().get("tagType")))) {
                    inherited.addGiven(tag.json(), tag.path().toStringPartial());
                    isAll |= !OwnValues.addRetyped(tag.before(), tag.json(), policy == CollisionPolicy.MergeOverwrite, names);
                }
            }
            for (JsonObject each : root == null ? List.<JsonObject>of() : children(root)) {
                inherited.addAll(each, "[" + base.getSource() + "]" + nameIn(each), isAll ? null : names);
            }
            for (Tag tag : tags) {
                if (tag.isWhole()) {
                    inherited.addWritten(tag.json(), tag.before(), tag.path().toStringFull(), policy == CollisionPolicy.MergeOverwrite);
                }
                inherited.leaveOut(OwnValues.in(tag.json(), tag.path().toStringFull()).keySet());
            }
            inherited.read();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (Exception e) {
            logger.warn("Could not read what UDT instances have from their definitions before writing under '{}'", base, e);
            inherited = null;
        }
    }

    /** What is in a folder goes beside it, so that one tag among thousands can be read again alone. */
    private void add(JsonObject typed, JsonObject there, TagPath path, String at, Before before) {
        JsonObject tag = named(typed);
        if (!isFolder(tag) && !(there != null && isFolder(there) && tag.get("tagType") == null)) {
            tags.add(new Tag(path, at, typed, there, there != null && before.isWhole(path)));
            return;
        }
        JsonArray nameless = new JsonArray();
        children(tag).stream().filter(each -> nameIn(named(each)) == null).forEach(nameless::add);
        List<JsonObject> inside = children(tag);
        tag.remove("tags");
        if (!nameless.isEmpty()) {
            tag.add("tags", nameless);
        }
        tags.add(new Tag(path, at, tag, there, false));
        Map<String, JsonObject> held = there == null ? Map.of() : byName(there);
        for (JsonObject each : inside) {
            String name = nameIn(named(each));
            if (name != null) {
                add(each, held.get(lower(name)), childPath(path, name), at + "/" + name, before);
            }
        }
    }

    /** Have the answer name the tags that were there already, as an import with Abort must. */
    NewTags namingThose(boolean names) {
        namesThose = names;
        return this;
    }

    /** The document was XML: every value is text, and a null and an empty text are the same. */
    NewTags fromText(boolean text) {
        isText = text;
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

    /** Whether its definition is enough to know it by: outside {@code _types_} nothing but an instance has one. */
    static boolean isInstanceByType(JsonObject tag, String path) {
        return "UdtInstance".equals(text(tag.get("tagType"))) && tag.get("typeId") instanceof JsonPrimitive typeId && !typeId.getAsString().isEmpty()
            && !lower(path).contains("]" + TYPES + "/");
    }

    static boolean isFolder(JsonObject tag) {
        return "Folder".equalsIgnoreCase(text(tag.get("tagType")));
    }

    /**
     * The document's tags: those of an export's {@code tags} list, or the one it is. The platform merges a provider's
     * {@code _types_} into its own whatever the policy, so the definitions and folders in it count as the tags here.
     * One that comes to the provider's root on its own, or in a folder with nothing else, goes in there as well.
     */
    static List<Top> tops(TagPath base, JsonObject document) {
        List<Top> out = new ArrayList<>();
        for (JsonObject tag : listed(document)) {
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
        return base.toStringPartial().isEmpty() && listed(document).stream().anyMatch(NewTags::isTypes);
    }

    static boolean isOnlyTypes(JsonObject typed) {
        List<String> kinds = new ArrayList<>();
        kindsIn(typed, kinds);
        return !kinds.isEmpty() && kinds.stream().allMatch("UdtType"::equals);
    }

    /** The kinds of the tags that are not folders. */
    private static void kindsIn(JsonObject typed, List<String> out) {
        JsonObject tag = named(typed);
        if (isFolder(tag) || tag.get("tagType") == null && tag.has("tags")) {
            children(tag).forEach(each -> kindsIn(each, out));
        } else {
            out.add(String.valueOf(text(tag.get("tagType"))));
        }
    }

    /** The document's own top-level tags, wherever they go. */
    static List<JsonObject> listed(JsonObject document) {
        JsonObject root = named(document);
        return isTag(root) ? List.of(document) : children(root);
    }

    private static boolean isTypes(JsonObject tag) {
        return TYPES.equalsIgnoreCase(nameIn(named(tag)));
    }

    static TagPath path(Top top) {
        String name = nameIn(named(top.json()));
        return name == null ? null : childPath(top.parent(), name);
    }

    static boolean isThere(TagProvider provider, TagPath path) throws Exception {
        return kindAt(provider, path) != null;
    }

    /** What kind of tag is there, or {@code null} for none. */
    static String kindAt(TagProvider provider, TagPath path) throws Exception {
        JsonObject config = config(fetch(provider, path, false, true));
        return config == null ? null : text(config.get("tagType"));
    }

    /** {@code tag} with nothing but the names of those of its tags that {@code held} has: nothing is asked of those. */
    private static JsonObject withoutHeld(JsonObject tag, JsonObject held, boolean stops) {
        if (held == null) {
            return tag;
        }
        JsonObject out = named(tag);
        Map<String, JsonObject> there = byName(held);
        JsonArray tags = new JsonArray();
        // Another tag than a folder is left as it is, whatever more the document has for it; but Ignore adds the members that
        // only the document's definition has.
        if (isFolder(out) && isFolder(held) || !stops && "UdtType".equals(text(held.get("tagType")))) {
            children(out).forEach(each -> tags.add(withoutHeld(each, there.get(lower(nameIn(each))), stops)));
        }
        out.entrySet().removeIf(each -> !"name".equals(each.getKey()));
        out.add("tags", tags);
        return out;
    }

    private static boolean definesTypes(JsonObject typed) {
        JsonObject tag = named(typed);
        return "UdtType".equals(text(tag.get("tagType"))) || children(tag).stream().anyMatch(NewTags::definesTypes);
    }

    // ---- after the write -------------------------------------------------------------------------------------------

    /**
     * Add what the gateway did not keep to the write's answer; the write itself has happened. {@code written}: when it
     * answered, by the gateway's clock.
     */
    void checkKept(JsonObject result, List<QualityCode> codes, long written) {
        if (tags.isEmpty()) {
            return;
        }
        boolean stopped = namesThose && !there.isEmpty();
        List<QualityCode> others = stopped ? codes.stream().filter(code -> !isAboutThose(code)).toList() : codes;
        List<String> lost = null;
        try {
            Found found = saveStayed(others, written);
            sayStayed(found);
            sayRetyped(found.lost(), written);
            if (nameless > 0) {
                found.lost().add(nameless + " of the file's tags without a name: not imported");
            }
            lost = notKept(found);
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

    /**
     * What a tag just saved has instead of the value it was sent, after another try; the tags in it are left out.
     */
    static List<String> stayedAfterSave(TagProvider provider, TagPath path, JsonObject before, JsonObject sent, long written)
            throws Exception {
        JsonObject own = sent.deepCopy();
        own.remove("tags");
        NewTags one = new NewTags(provider, path.getParentPath(), List.of(new Tag(path, path.getItemName(), own, before, true)), CollisionPolicy.Overwrite);
        one.open = one.tags;
        Found found = one.saveStayed(List.of(), written);
        found.lost().clear();
        found.lost().addAll(one.misread(found.values()));
        one.sayStayed(found);
        return found.lost();
    }

    /**
     * Save the value alone, once more, for the tags that do not have the one they were sent. The platform leaves a tag its
     * old one when only one of the two configurations says "enabled": true, and gives a tag that becomes a memory tag
     * again the one it had as such. A tag that somebody has written since is theirs. Saving one member of an instance can
     * bring back another one's old value, so there is another look after each time.
     */
    private Found saveStayed(List<QualityCode> codes, long written) throws Exception {
        Set<String> theirs = new HashSet<>();
        long since = written;
        for (int tries = 0; ; tries++) {
            Found found = found(codes);
            found.stayed().keySet().removeAll(theirs);
            theirs.addAll(writtenSince(provider, found.stayed().keySet(), since));
            found.stayed().keySet().removeAll(theirs);
            if (tries == MAX_TRIES || found.stayed().values().stream().allMatch(each -> each.again() == null)) {
                return found;
            }
            for (var each : found.stayed().entrySet()) {
                if (each.getValue().again() != null) {
                    provider.saveTagConfigsAsync(TagUtilities.toTagConfiguration(
                            HandlerSupport.WHOLE_GSON.toJson(ExactNumbers.asText(each.getValue().again())), parse(each.getKey()).getParentPath()),
                        each.getValue().policy(), SecurityContext.systemContext())
                        .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS);
                }
            }
            since = System.currentTimeMillis();
        }
    }

    private static final int MAX_TRIES = 3;

    private void sayStayed(Found found) {
        found.stayed().values().stream()
            .filter(each -> found.lost().stream().noneMatch(said -> said.contains("'" + each.at() + "'")))
            .map(Stayed::said).filter(Objects::nonNull).toList().forEach(found.lost()::add);
    }

    /** Those of these tags whose value is newer than that. One that is disabled, or in a definition, has no reading. */
    static List<String> writtenSince(TagProvider provider, Collection<String> paths, long since) throws Exception {
        List<String> asked = List.copyOf(paths);
        if (asked.isEmpty()) {
            return asked;
        }
        List<QualifiedValue> read = provider.readAsync(new ArrayList<>(asked.stream().map(TagRouteHandler::parse).toList()),
            SecurityContext.systemContext()).get(TagRouteHandler.TIMEOUT_SECONDS, TimeUnit.SECONDS);
        return IntStream.range(0, asked.size()).filter(i -> read.get(i).getQuality().isGood() && read.get(i).getTimestamp() != null
            && read.get(i).getTimestamp().getTime() > since).mapToObj(asked::get).toList();
    }

    /** What became of the instances' own values when the document gave their members another data type. */
    private void sayRetyped(List<String> lost, long written) throws Exception {
        List<Tag> can = policy != CollisionPolicy.Overwrite && policy != CollisionPolicy.MergeOverwrite ? List.of()
            : tags.stream().filter(each -> each.isWhole() && (definesTypes(each.before()) ? changesTypes
                : policy == CollisionPolicy.MergeOverwrite && hasParameters(each.json()))).toList();
        if (policy == CollisionPolicy.MergeOverwrite) {
            Map<String, JsonElement> had = new LinkedHashMap<>();
            tags.stream().filter(Tag::isWhole).forEach(each -> addRetyped(each.json(), each.before(), each.path().toStringFull(), had));
            lost.addAll(OwnValues.changed(provider, had, null, written, typed));
        }
        if (inherited != null) {
            lost.addAll(inherited.lost(written));
        }
        if (can.isEmpty()) {
            return;
        }
        Map<String, JsonObject> now = stored(provider, can.stream().map(Tag::path).toList(), true);
        Set<String> names = new HashSet<>();
        boolean known = true;
        for (Tag tag : can) {
            JsonObject stored = now.get(key(tag.path()));
            Set<String> some = stored == null ? Set.of() : OwnValues.retyped(tag.before(), stored);
            if (policy == CollisionPolicy.MergeOverwrite && (some == null || !some.isEmpty())) {
                String path = tag.path().toStringFull();
                Map<String, JsonElement> had = OwnValues.in(tag.before(), path);
                OwnValues.in(tag.json(), path).keySet().forEach(given -> had.keySet().removeIf(given::equalsIgnoreCase));
                addNew(lost, OwnValues.changed(provider, had, some, written, typed));
            }
            if (stored != null && definesTypes(stored)) {
                known &= some != null;
                names.addAll(some == null ? Set.of() : some);
            }
        }
        if (changesTypes && owned == null && (!known || !names.isEmpty())) {
            lost.add(OwnValues.NOT_COMPARED);
        } else if (changesTypes && (!known || !names.isEmpty())) {
            // What the document itself has has been compared; a merge leaves a tag's other values.
            boolean merges = policy == CollisionPolicy.MergeOverwrite;
            Set<String> ours = tags.stream().filter(tag -> !isFolder(named(tag.json())))
                .flatMap(tag -> merges ? OwnValues.in(tag.json(), key(tag.path())).keySet().stream().map(NewTags::lower) : Stream.of(key(tag.path())))
                .collect(Collectors.toSet());
            owned.keySet().removeIf(path -> merges ? ours.contains(lower(path)) : isUnder(path, ours));
            addNew(lost, OwnValues.changed(provider, owned, known ? names : null, written, typed));
        }
    }

    /** A value can be lost for two reasons, its tag's own new data type and a parameter's or the definition's: it is named once. */
    private static void addNew(List<String> lost, List<String> more) {
        Set<String> said = new HashSet<>(lost);
        more.stream().filter(said::add).forEach(lost::add);
    }

    /** Add the values, by path, of the tags that the document gives another data type and no value. */
    private static void addRetyped(JsonObject typed, JsonObject before, String path, Map<String, JsonElement> out) {
        JsonObject tag = named(typed);
        if (tag.has("dataType") && !tag.has("value") && before.has("value") && !before.get("value").isJsonNull()
            && !(before.has("dataType") && HandlerSupport.sameJson(tag.get("dataType"), before.get("dataType")))) {
            out.put(path, before.get("value"));
        }
        Map<String, JsonObject> there = byName(before);
        for (JsonObject child : children(tag)) {
            JsonObject was = nameIn(named(child)) == null ? null : there.get(lower(nameIn(named(child))));
            if (was != null) {
                addRetyped(child, was, path + "/" + nameIn(was), out);
            }
        }
    }

    /** Whether it is inside one of these, which are in lower case. */
    private static boolean isUnder(String path, Set<String> ours) {
        String in = lower(path);
        for (int end = in.lastIndexOf('/'); end > 0; end = in.lastIndexOf('/', end - 1)) {
            if (ours.contains(in.substring(0, end))) {
                return true;
            }
        }
        return false;
    }

    static boolean hasParameters(JsonObject typed) {
        JsonObject tag = named(typed);
        return tag.has("parameters") || children(tag).stream().anyMatch(NewTags::hasParameters);
    }

    /** The platform's own refusal of a tag that was there: "Tag '[default]a/b' already exists, and ...". */
    private boolean isAboutThose(QualityCode code) {
        String said = code.isGood() ? null : code.getDiagnosticMessage();
        if (said == null) {
            return false;
        }
        // Nothing can be put in one that is no folder: what the document's folder has there goes with it.
        boolean refusesInside = said.contains("cannot accept children");
        if (!refusesInside && !said.contains("already exists")) {
            return false;
        }
        if (thereWithout == null) {
            thereWithout = there.keySet().stream().map(path -> path.substring(path.indexOf(']') + 1)).collect(Collectors.toSet());
        }
        // A name can have a quote in it.
        for (int from = said.indexOf('\''); from >= 0; from = said.indexOf('\'', from + 1)) {
            for (int to = said.indexOf('\'', from + 1); to >= 0; to = said.indexOf('\'', to + 1)) {
                String path = said.substring(from + 1, to);
                if (isOfThose(path) || refusesInside && isInThose(path)) {
                    return true;
                }
            }
        }
        return false;
    }

    /** The paths in {@link #there} without the tag provider's name, which the platform also leaves out. */
    private Set<String> thereWithout;

    private boolean isOfThose(String path) {
        return there.containsKey(path) || thereWithout.contains(path);
    }

    private boolean isInThose(String path) {
        return IntStream.range(0, path.length()).anyMatch(i -> path.charAt(i) == '/' && isOfThose(path.substring(0, i)));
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

    private Found found(List<QualityCode> codes) throws Exception {
        // The platform names what it refused itself.
        boolean good = codes.stream().allMatch(QualityCode::isGood);
        Found found = new Found();
        if (open == null) {
            open = unconfirmed();
        }
        Set<Tag> doubtful = Collections.newSetFromMap(new IdentityHashMap<>());
        doubtful.addAll(open);
        tags.stream().filter(each -> !doubtful.contains(each) && !isFolder(named(each.json()))).forEach(each -> found.seen().add(key(each.path())));
        Map<String, JsonObject> now = stored(provider, open.stream().filter(each -> !isFolder(named(each.json()))).map(Tag::path).toList(), true);
        now.putAll(stored(provider, open.stream().filter(each -> isFolder(named(each.json()))).map(Tag::path).toList(), false));
        if (policy == CollisionPolicy.Rename) {
            found.lost().addAll(renamedMeanwhile(base.getSource(), tags.stream().map(Tag::path).toList(), codes));
        }
        Set<String> notMade = new HashSet<>();
        for (Tag tag : open) {
            String path = tag.path().toStringFull();
            JsonObject stored = now.get(key(tag.path()));
            if (isUnder(path, notMade)) {
                // Said of the folder.
                continue;
            }
            if (isFolder(named(tag.json())) && (stored == null || !isFolder(stored))) {
                notMade.add(lower(path));
            }
            compare(tag.json(), stored, tag.before(), path, tag.at(), false, good, found);
        }
        return found;
    }

    /** In one batch of readings: the tags that are there as they were sent need no configuration read, which takes ten times as long. */
    private List<Tag> unconfirmed() throws Exception {
        List<List<Asked>> asked = new ArrayList<>();
        Set<String> names = new HashSet<>();
        for (Tag tag : tags) {
            List<Asked> of = new ArrayList<>();
            // A whole configuration was read where more than a value can have changed.
            boolean isPlain = !tag.isWhole() && ask(tag.json(), tag.path().toStringFull(), false, of, names)
                && (policy != CollisionPolicy.Overwrite || tag.before() == null || askOld(tag.json(), tag.before(), tag.path().toStringFull(), false, of));
            asked.add(isPlain ? of : null);
        }
        // A configuration is read after the work that the write has left behind, such as an old value that comes back.
        TagRouteHandler.fetch(provider, tags.get(tags.size() - 1).path(), false, true);
        Readings read = Readings.of(provider, asked.stream().filter(Objects::nonNull).flatMap(List::stream).map(Asked::path).distinct().toList());
        return IntStream.range(0, tags.size()).filter(i -> asked.get(i) == null || !asked.get(i).stream().allMatch(each -> isAsSent(each, read)))
            .mapToObj(tags::get).toList();
    }

    private boolean isAsSent(Asked asked, Readings read) {
        JsonElement has = read.value(asked.path());
        if (asked.isOld()) {
            return has != null && !isOldValue(asked.sent(), has, true);
        }
        return has != null && (asked.sent() == null || asked.path().endsWith(".TypeId")
            ? asked.sent() == null || typeName(asked.sent().getAsString()).equalsIgnoreCase(typeName(String.valueOf(text(has))))
            : isSameValue(asked.sent(), has));
    }

    /** Add what to read for this tag, and those in it; {@code false} when readings cannot tell whether it is as it was sent. */
    private boolean ask(JsonObject typed, String path, boolean inside, List<Asked> out, Set<String> names) {
        JsonObject tag = named(typed);
        String kind = text(tag.get("tagType"));
        List<JsonObject> children = children(tag);
        if (kind == null) {
            // One that was there, of which nothing is asked.
            return !inside && children.isEmpty() && tag.keySet().stream().allMatch(STRUCTURE::contains);
        }
        if (!KINDS.contains(kind) || "UdtType".equals(kind) || !names.add(lower(path)) && !"Folder".equals(kind)) {
            return false;
        }
        boolean hasReading = "AtomicTag".equals(kind) && tag.has("value") && !tag.get("value").isJsonNull() && ValueTypes.usesValue(tag);
        if (!hasReading && !isInstanceByType(tag, path)) {
            // A folder has no value.
            out.add(new Asked(path + ".TagType", tag.get("tagType"), false));
        }
        for (var each : tag.entrySet()) {
            String key = each.getKey();
            JsonElement sent = each.getValue();
            if ("typeId".equals(key) && sent instanceof JsonPrimitive) {
                out.add(new Asked(path + ".TypeId", sent, false));
            } else if ("parameters".equals(key) && sent instanceof JsonObject given && "UdtInstance".equals(kind)) {
                for (var parameter : given.entrySet()) {
                    JsonElement value = parameter.getValue() instanceof JsonObject one ? one.get("value") : null;
                    if (value instanceof JsonObject || value instanceof JsonArray) {
                        return false;
                    }
                    out.add(new Asked(path + "/Parameters." + parameter.getKey(), value, false));
                }
            } else if ("value".equals(key)) {
                if (sent instanceof JsonObject) {
                    return false;
                }
                if (ValueTypes.usesValue(tag)) {
                    out.add(new Asked(path, sent, false));
                    if (inside && sent instanceof JsonPrimitive) {
                        // Its definition may scale it, and then it reads another number than it has.
                        out.add(new Asked(path + ".ScaleMode", new JsonPrimitive("Off"), false));
                    }
                }
            } else if (!STRUCTURE.contains(key) && !(hasReading && ("dataType".equals(key) || "valueSource".equals(key))) && !(isText && !skips && !sent.isJsonNull())) {
                if (!(sent instanceof JsonPrimitive) || "scaleMode".equals(key) && !"Off".equals(text(sent))) {
                    return false;
                }
                out.add(new Asked(path + "." + key, sent, false));
            }
        }
        for (JsonObject child : children) {
            String name = nameIn(named(child));
            if (name == null || !ask(child, path + "/" + name, true, out, names)) {
                return false;
            }
        }
        return true;
    }

    /** Add the values of its own that a member had and the document does not give it. */
    private boolean askOld(JsonObject typed, JsonObject before, String path, boolean inside, List<Asked> out) {
        JsonObject tag = named(typed);
        JsonElement was = before.get("value");
        if (inside && !tag.has("value") && was != null) {
            if (was instanceof JsonObject) {
                return false;
            }
            if (ValueTypes.usesValue(before)) {
                out.add(new Asked(path, was, true));
            }
        }
        Map<String, JsonObject> given = byName(tag);
        return children(before).stream().allMatch(each ->
            askOld(given.getOrDefault(lower(nameIn(each)), new JsonObject()), each, path + "/" + nameIn(each), true, out));
    }

    private List<String> notKept(Found found) throws Exception {
        List<String> out = found.lost();
        out.addAll(notInherited(found.left()));
        misread(found.values().stream().filter(each -> out.stream().noneMatch(said -> said.contains("'" + each.at() + "'"))).toList())
            .forEach(out::add);
        return out;
    }

    /**
     * With Rename every name was free when the document was made. If the platform gave a top-level tag another one,
     * somebody took it in between, and what is in the tag may have gone to theirs.
     */
    static List<String> renamedMeanwhile(String provider, List<TagPath> expected, List<QualityCode> codes) {
        Set<String> folders = expected.stream().map(path -> key(path.getParentPath())).collect(Collectors.toSet());
        Set<String> names = expected.stream().map(NewTags::key).collect(Collectors.toSet());
        return codes.stream().filter(QualityCode::isGood).map(QualityCode::getDiagnosticMessage).filter(Objects::nonNull)
            .map(path -> parse("[" + provider + "]" + path))
            .filter(path -> path != null && path.getParentPath() != null && folders.contains(key(path.getParentPath()))
                && !names.contains(key(path)))
            .map(path -> "'" + path.getItemName() + "' is a name that the gateway chose, because the one it was to have was taken"
                + " meanwhile: not everything may be in it").toList();
    }

    /** The settings left out that are not what the tag has from its definition, or by default, anyway. */
    private List<String> notInherited(List<Left> left) throws Exception {
        Map<String, JsonObject> inherited = new HashMap<>();
        for (TagConfigurationModel model : TagRouteHandler.fetchAll(provider,
                left.stream().filter(Left::inside).map(each -> parse(each.path())).toList(), false, false)) {
            inherited.put(key(model.getPath()), TagRouteHandler.inheritedJson(model.getPath(), model));
        }
        List<String> out = new ArrayList<>();
        for (Left each : left) {
            JsonObject has = inherited.getOrDefault(lower(each.path()), new JsonObject());
            List<String> missing = each.settings().entrySet().stream()
                .filter(setting -> !"value".equals(setting.getKey()) && !isCovered(setting.getKey(), setting.getValue(), has))
                .map(Map.Entry::getKey).toList();
            if (!missing.isEmpty()) {
                out.add(String.join(", ", missing) + ": not kept for '" + each.at() + "'"
                    + (each.inside() ? ", which goes by its UDT definition" : ""));
            }
            JsonElement sent = each.settings().get("value");
            JsonElement reads = has.has("value") ? has.get("value") : JsonNull.INSTANCE;
            if (sent != null && !isSame(sent, reads) && ValueTypes.usesValue(provider, parse(each.path()), each.settings(), has)) {
                out.add((sent instanceof JsonObject ? "A table or document" : TagRouteHandler.brief(asJson(sent)))
                    + " was not kept: the gateway reads " + (reads.isJsonNull() ? "no value" : TagRouteHandler.brief(reads))
                    + " for '" + each.at() + "'");
            }
        }
        return out;
    }

    /** What the platform merges one by one, and by what it knows each of them. Everything else the one of the document replaces. */
    private static final Map<String, String> MERGED = Map.of("alarms", "name", "eventScripts", "eventid");

    /** Whether the gateway has this setting as it was sent. With a merge, alarms and scripts that the document does not name stay. */
    private boolean isKept(String key, JsonElement sent, JsonElement has) {
        String by = policy == CollisionPolicy.MergeOverwrite ? MERGED.get(key) : null;
        if (by == null || !(sent instanceof JsonArray mine) || !(has instanceof JsonArray theirs)) {
            return isSame(sent, has);
        }
        Map<String, JsonObject> stored = byId(theirs, by);
        return byId(mine, by).entrySet().stream().allMatch(each -> {
            JsonObject there = stored.get(each.getKey());
            return there != null && each.getValue().entrySet().stream().allMatch(one -> there.has(one.getKey()) && isSame(one.getValue(), there.get(one.getKey())));
        });
    }

    /** Of two with one name the second is merged into the first. */
    private static Map<String, JsonObject> byId(JsonArray list, String by) {
        Map<String, JsonObject> out = new HashMap<>();
        for (JsonElement each : list) {
            if (each instanceof JsonObject one) {
                one.entrySet().forEach(entry -> out.computeIfAbsent(String.valueOf(text(one.get(by))), id -> new JsonObject()).add(entry.getKey(), entry.getValue()));
            }
        }
        return out;
    }

    private boolean isCovered(String key, JsonElement sent, JsonObject has) {
        if (has.has(key)) {
            return isSame(sent, has.get(key));
        }
        // Without a definition's, it is as the platform has it by default, and null asks for no more than that.
        return sent.isJsonNull() || sent instanceof JsonArray list && list.isEmpty()
            || sent instanceof JsonObject object && object.size() == 0 || isSame(sent, byDefault(key));
    }

    private static JsonElement byDefault(String key) {
        Property<?> property = TagPropertyDirectory.getInstance().locate(key);
        return TagRouteHandler.plain(property == null ? null : property.getDefaultValue());
    }

    private static String notMade(String at) {
        return "'" + at + "' was not made: the gateway does not have it";
    }

    /**
     * Compare a tag of the document, and those in it, with what the gateway has stored. {@code inside}: the tag is part
     * of a UDT, so what it leaves out it inherits. {@code good}: the platform refused nothing, so what is missing is ours
     * to name.
     */
    private void compare(JsonObject typed, JsonObject stored, JsonObject before, String path, String at, boolean inside, boolean good,
                         Found found) {
        JsonObject tag = named(typed);
        String kind = text(tag.get("tagType"));
        if (kind != null && !"Folder".equals(kind) && !found.seen().add(lower(path))) {
            found.lost().add("'" + at + "' is in the file twice, and only one of them can be there");
            return;
        }
        if (stored == null) {
            if (good) {
                found.lost().add(notMade(at));
            }
            return;
        }
        String is = text(stored.get("tagType"));
        if (kind != null && KINDS.contains(kind) && !kind.equals(is)) {
            found.lost().add("'" + at + "' was not made: what is there is " + called(is) + ", and stays that");
            return;
        }
        boolean noneToo = isText && stored.get("value") instanceof JsonNull && tag.has("value") && isEmptyText(tag.get("value"));
        if (noneToo) {
            tag.remove("value");
        }
        if (kind != null) {
            found.lost().addAll(TagRouteHandler.valuesNotKept(tag, stored, at, skips,
                () -> ValueTypes.usesValue(provider, parse(path), tag, stored)));
            compareSettings(tag, stored, path, at, inside, found);
        }
        if (kind != null && !noneToo) {
            compareValue(tag, stored, before, path, at, inside, found);
        }
        String was = before == null ? null : text(before.get("typeId"));
        String goesBy = text(stored.get("typeId"));
        if (policy == CollisionPolicy.MergeOverwrite && was != null && goesBy != null
            && !typeName(was).equalsIgnoreCase(typeName(goesBy)) && children(before).stream().anyMatch(NewTags::hasItsOwn)) {
            found.lost().add("'" + at + "' goes by another definition now, '" + goesBy
                + "': what its members had of their own before is not kept");
        }
        boolean part = inside || "UdtInstance".equals(is) || text(stored.get("typeId")) != null;
        Map<String, JsonObject> now = byName(stored);
        Map<String, JsonObject> then = before == null ? Map.of() : byName(before);
        for (JsonObject child : children(tag)) {
            String name = nameIn(named(child));
            if (name == null) {
                found.lost().add("a tag without a name in '" + at + "': not imported");
            } else {
                compare(child, now.remove(lower(name)), then.get(lower(name)), path + "/" + name, at + "/" + name, part, good, found);
            }
        }
        if (policy == CollisionPolicy.Overwrite && part) {
            // Members that the document gives nothing: the definition's again.
            now.forEach((name, member) -> compare(bare(member), member, then.get(name), path + "/" + name,
                at + "/" + nameIn(member), true, good, found));
        }
        now.entrySet().stream().filter(each -> each.getKey().matches(".*_duplicate_\\d+") && !then.containsKey(each.getKey()))
            .forEach(each -> found.lost().add("'" + at + "/" + nameIn(each.getValue())
                + "' was made by the gateway: a member of that name came from the definition it builds on as well"));
    }

    private void compareValue(JsonObject tag, JsonObject stored, JsonObject before, String path, String at, boolean inside, Found found) {
        JsonElement sent = tag.get("value");
        JsonElement kept = stored.get("value");
        JsonElement was = before == null ? null : before.get("value");
        if (kept == null || !ValueTypes.usesValue(stored)) {
            return;
        }
        String type = text(stored.get("dataType"));
        boolean isNamed = tag.get("dataType") instanceof JsonPrimitive;
        if (!isNamed && !(sent instanceof JsonPrimitive) && sent != null && kept instanceof JsonPrimitive text && text.isString() && !isTable(kept)
            || ValueTypes.isSameMoment(sent, kept)) {
            // A list or a document as the text that the tag's type has of it; a date without the part of a millisecond.
            return;
        }
        // A Document and its text are two values; an XML file has the text of both.
        boolean isItsText = "Document".equals(type) && sent != null && (isText
            ? kept instanceof JsonPrimitive && !(asTyped(sent, kept, type) instanceof JsonPrimitive) : !HandlerSupport.sameJson(sent, kept));
        if (sent != null && !isItsText && isSameValue(sent, kept)) {
            return;
        }
        if (sent == null) {
            if (inside && policy == CollisionPolicy.Overwrite && was != null && isOldValue(was, kept, before.has(Before.IS_READ))) {
                JsonObject without = stored.deepCopy();
                without.remove("value");
                found.stayed().put(path, new Stayed(at, "'" + at + "' still has a value of its own " + TagRouteHandler.brief(kept),
                    CollisionPolicy.Overwrite, without));
            }
            return;
        }
        if (!ValueTypes.usesValue(provider, parse(path), tag, stored)) {
            return;
        }
        boolean isSure = isComparable(sent, kept);
        String said = TagRouteHandler.brief(sent) + " was not kept: '" + at + "' has " + TagRouteHandler.brief(kept);
        if (before != null && (isText && isItsText || was != null && (isOldValue(was, kept, before.has(Before.IS_READ)) || !fits(was, kept, stored, true)) || isAnotherSort(before, stored))) {
            JsonObject again = new JsonObject();
            again.add("name", stored.get("name"));
            again.add("tagType", stored.get("tagType"));
            if (stored.has("dataType")) {
                again.add("dataType", stored.get("dataType"));
            }
            again.add("value", isText ? asTyped(sent, kept, type) : sent);
            found.stayed().put(path, new Stayed(at, isSure ? said : null, CollisionPolicy.MergeOverwrite, again));
        } else if (isText ? isSure && (was == null || !fits(sent, kept, stored, !isNamed)) : before == null || !fits(sent, kept, stored, !isNamed) || isWhatThePlatformMadeOfIt(tag, stored)) {
            // A new tag can have the value of one that was deleted there a moment before.
            found.stayed().put(path, new Stayed(at, said, null, null));
        }
    }

    /** {@code isRead}: {@code was} is what the tag read, which a default deadband keeps a little away from what it had. */
    private boolean isOldValue(JsonElement was, JsonElement kept, boolean isRead) {
        return isSameValue(was, kept) || isRead && was instanceof JsonPrimitive mine && kept instanceof JsonPrimitive theirs && mine.isNumber() && theirs.isNumber()
            && mine.getAsBigDecimal().subtract(theirs.getAsBigDecimal()).abs().compareTo(Before.LEAST_DEADBAND) <= 0;
    }

    /** Whether the tag has a value of another sort than before, so that an old one cannot be told by comparing. */
    private static boolean isAnotherSort(JsonObject before, JsonObject stored) {
        String source = text(before.get("valueSource"));
        String now = text(stored.get("valueSource"));
        return source != null && !"memory".equals(source) && (now == null || "memory".equals(now))
            || stored.has("dataType") && !(before.has("dataType") && HandlerSupport.sameJson(before.get("dataType"), stored.get("dataType")));
    }

    private boolean fits(JsonElement sent, JsonElement kept, JsonObject stored, boolean isBrought) {
        String type = text(stored.get("dataType"));
        TagRouteHandler.Range range = type == null ? null : TagRouteHandler.wholeRange(type, sent);
        return type != null ? ValueTypes.problem(type, sent, isBrought || isText) == null
            && (range == null || TagRouteHandler.misfit(isText ? asTyped(sent, kept, type) : sent, range) == null)
            : !(kept instanceof JsonPrimitive one) || one.isString() || ValueTypes.problem(one.isBoolean() ? "Boolean" : "Float8", sent) == null
                || !one.isBoolean() && ValueTypes.problem("DateTime", sent) == null;
    }

    /** An XML file's text as a JSON document has the value. */
    private JsonElement asTyped(JsonElement sent, JsonElement kept, String type) {
        if (sent == null) {
            return JsonNull.INSTANCE;
        }
        if ("String".equals(type) || "Text".equals(type) || type == null && kept instanceof JsonPrimitive one && one.isString()) {
            return sent;
        }
        if (!"StringArray".equals(type) && asJson(sent) instanceof JsonArray list) {
            return list;
        }
        return sent instanceof JsonPrimitive text && GROUPED.matcher(text.getAsString()).matches()
            ? new JsonPrimitive(text.getAsString().replace(",", "")) : isEmptyText(sent) ? JsonNull.INSTANCE : asJson(sent);
    }

    /** Rather than what somebody wrote there meanwhile. */
    private static boolean isWhatThePlatformMadeOfIt(JsonObject tag, JsonObject stored) {
        JsonObject typed = bare(tag);
        typed.add("dataType", stored.has("dataType") ? stored.get("dataType") : tag.get("dataType"));
        typed.add("value", tag.get("value"));
        JsonElement made = typed.get("dataType") instanceof JsonPrimitive ? TagRouteHandler.asRead(typed).get("value") : null;
        return made != null && HandlerSupport.sameJson(made, stored.get("value"))
            || tag.get("value") instanceof JsonArray && stored.get("value") instanceof JsonPrimitive;
    }

    private boolean isSameValue(JsonElement sent, JsonElement kept) {
        if (sent instanceof JsonArray mine && kept instanceof JsonArray theirs && mine.size() == theirs.size()) {
            return IntStream.range(0, mine.size()).allMatch(i -> isSameValue(mine.get(i), theirs.get(i)));
        }
        if (isText && asJson(sent) instanceof JsonObject mine && asJson(kept) instanceof JsonObject theirs && mine.has("rows") && theirs.has("rows")) {
            return isSameValue(mine.get("rows"), theirs.get("rows"));
        }
        if (sent instanceof JsonArray list && list.size() == 1 && kept instanceof JsonPrimitive) {
            return isSameValue(list.get(0), kept);
        }
        if (sent instanceof JsonPrimitive && kept instanceof JsonArray && ValueTypes.listIn(sent, true) instanceof JsonArray list && isSameValue(list, kept)) {
            return true;
        }
        return isSame(sent, kept) || ValueTypes.isConverted(sent, kept) || "".equals(text(sent)) && "{\"columns\":[],\"rows\":[]}".equals(text(kept));
    }

    /** Whether a member has anything that is not its definition's. */
    private static boolean hasItsOwn(JsonObject member) {
        return member.keySet().stream().anyMatch(key -> !STRUCTURE.contains(key)) || children(member).stream().anyMatch(NewTags::hasItsOwn);
    }

    private static JsonObject bare(JsonObject tag) {
        JsonObject out = new JsonObject();
        out.add("name", tag.get("name"));
        out.add("tagType", tag.get("tagType"));
        return out;
    }

    /** Whether two that are not the same surely differ: the text of a date in an XML file is not what is stored. */
    private boolean isComparable(JsonElement typedSent, JsonElement typedKept) {
        JsonElement sent = asJson(typedSent);
        JsonElement kept = asJson(typedKept);
        if (!isText || sent.isJsonNull() || kept.isJsonNull()) {
            return true;
        }
        if (sent instanceof JsonArray mine && kept instanceof JsonArray theirs) {
            boolean surely = mine.size() != theirs.size();
            for (int i = 0; i < mine.size() && !surely; i++) {
                surely = !isSameValue(mine.get(i), theirs.get(i)) && isComparable(mine.get(i), theirs.get(i));
            }
            return surely;
        }
        if (sent instanceof JsonObject mine && kept instanceof JsonObject theirs) {
            return !mine.has("rows") || !theirs.has("rows") || isComparable(mine.get("rows"), theirs.get("rows"));
        }
        if (sent instanceof JsonArray) {
            return true;
        }
        return sent instanceof JsonPrimitive mine && kept instanceof JsonPrimitive theirs
            && (!theirs.isNumber() || isNumber(mine) || ValueTypes.asDate(mine.getAsString()) != null);
    }

    private static String called(String kind) {
        return switch (kind == null ? "" : kind) {
            case "Folder" -> "a folder";
            case "UdtInstance" -> "a UDT instance";
            case "UdtType" -> "a UDT definition";
            default -> "a tag";
        };
    }

    private void compareSettings(JsonObject tag, JsonObject stored, String path, String at, boolean inside, Found found) {
        String type = text(tag.get("typeId"));
        String goesBy = text(stored.get("typeId"));
        if (type != null && goesBy != null && !typeName(type).equalsIgnoreCase(typeName(goesBy))) {
            found.lost().add("'" + at + "' goes by the definition '" + goesBy + "', not '" + type + "'");
        }
        JsonElement sent = tag.get("value");
        JsonElement kept = stored.get("value");
        // With another value stored, or none, valuesNotKept has said so.
        if (sent != null && kept != null && !kept.isJsonNull() && !(isText && isEmptyText(sent)) && !(tag.get("dataType") instanceof JsonPrimitive) && !isOther(sent, kept)) {
            found.values().add(new Value(path, at, sent, kept));
        }
        JsonObject left = new JsonObject();
        List<String> others = new ArrayList<>();
        JsonObject read = null;
        for (var each : tag.entrySet()) {
            String key = each.getKey();
            boolean skipped = skips && inside && !"defaultValue".equals(key);
            // An XML file writes numbers as a reader likes them, with a comma for the thousands, and other codes for some
            // settings: of those only what was lost is said.
            if (STRUCTURE.contains(key) || isText && !skipped && !"value".equals(key) && !each.getValue().isJsonNull()) {
                continue;
            }
            if (!stored.has(key)) {
                if (skipped || inside && "value".equals(key) || !COMPARED_ELSEWHERE.contains(key)) {
                    left.add(key, each.getValue());
                }
            } else if (!COMPARED_ELSEWHERE.contains(key) && !isSame(each.getValue(), stored.get(key))) {
                // As the platform's own parser reads it: it has other words for some of them.
                read = read != null ? read : isText ? tag : TagRouteHandler.asRead(tag);
                if (!isKept(key, each.getValue(), stored.get(key)) && !isKept(key, read.has(key) ? read.get(key) : JsonNull.INSTANCE, stored.get(key))) {
                    others.add(key);
                }
            }
        }
        if (left.size() > 0) {
            found.left().add(new Left(path, at, inside, left));
        }
        if (!others.isEmpty()) {
            found.lost().add(String.join(", ", others) + ": the gateway has something else for '" + at + "'");
        }
    }

    private static final Pattern TYPE_PREFIX = Pattern.compile("(?i)^(\\[[^]]*])?(_types_/)?");

    /** A type ID without the provider and {@code _types_}, which it may have. */
    static String typeName(String typeId) {
        return TYPE_PREFIX.matcher(typeId).replaceFirst("");
    }

    /**
     * The nulls sent for values that the tag, or a member of the instance, did not keep: it has another value again,
     * its definition's. For a save, whose other settings somebody else may have changed since.
     */
    static List<String> nullsNotKept(TagProvider provider, TagPath path, JsonObject sent, JsonObject stored) throws Exception {
        NewTags tags = new NewTags(provider, path, List.of(), CollisionPolicy.Overwrite);
        List<Left> left = new ArrayList<>();
        tags.missingNulls(sent, stored, path.toStringFull(), path.getItemName(), left);
        return tags.notInherited(left);
    }

    private void missingNulls(JsonObject typed, JsonObject stored, String path, String at, List<Left> out) {
        JsonObject tag = named(typed);
        if (stored == null) {
            return;
        }
        if (tag.get("value") instanceof JsonNull && !stored.has("value")) {
            JsonObject value = new JsonObject();
            value.add("value", JsonNull.INSTANCE);
            out.add(new Left(path, at, true, value));
        }
        Map<String, JsonObject> now = byName(stored);
        for (JsonObject child : children(tag)) {
            String name = nameIn(named(child));
            missingNulls(child, now.get(lower(name)), path + "/" + name, at + "/" + name, out);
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
        values.forEach(each -> paths.add(parse(each.path() + ".ValueSource")));
        values.forEach(each -> paths.add(parse(each.path() + ".ScaleMode")));
        List<QualifiedValue> read = provider.readAsync(paths, SecurityContext.systemContext())
            .get(TagRouteHandler.TIMEOUT_SECONDS, TimeUnit.SECONDS);
        List<String> out = new ArrayList<>();
        for (int i = 0; i < values.size(); i++) {
            String type = TagRouteHandler.goodText(read.get(i));
            boolean isRead = read.get(values.size() + i).getQuality().isGood() && read.get(values.size() + i).getValue() != null;
            if (isText && (type == null || type.startsWith("DateTime") && isRead)) {
                // How an XML file writes a date is for the platform to know.
                continue;
            }
            Value value = !isText ? values.get(i)
                : new Value(values.get(i).path(), values.get(i).at(), asTyped(values.get(i).sent(), JsonNull.INSTANCE, type), values.get(i).kept());
            QualifiedValue reading = read.get(values.size() + i);
            String source = TagRouteHandler.goodText(read.get(2 * values.size() + i));
            if (source != null && !"memory".equalsIgnoreCase(source) || reading.getQuality().isGood() && isSameValue(value.sent(), json(reading.getValue()))) {
                continue;
            }
            TagRouteHandler.Range range = type == null ? null : TagRouteHandler.wholeRange(type, value.sent());
            JsonPrimitive misfit = range == null ? null : TagRouteHandler.misfit(value.sent(), range);
            if (misfit != null) {
                out.add(TagRouteHandler.brief(misfit) + " was not kept: '" + value.at() + "' is " + type + ", which holds whole numbers from "
                    + range.min() + " to " + range.max());
            } else if (type != null && ValueTypes.problem(type, value.sent(), true) != null) {
                out.add(TagRouteHandler.brief(value.sent()) + " was not kept: '" + value.at() + "' is " + type);
            } else if (!isText && "Document".equals(type) && value.sent() instanceof JsonArray && !HandlerSupport.sameJson(value.sent(), value.kept())) {
                // Without its type beside it, the platform reads ["3"] as [3].
                out.add(TagRouteHandler.brief(value.sent()) + " was not kept: '" + value.at() + "' has " + TagRouteHandler.brief(value.kept()));
            } else if (!isText && "Off".equals(TagRouteHandler.goodText(read.get(3 * values.size() + i))) && reading.getQuality().isGood() && (type == null
                    ? isOtherPlain(value.sent(), TagRouteHandler.plain(reading.getValue()))
                    : ExactNumbers.isBeyondDouble(value.sent()) && isOther(value.sent(), json(reading.getValue())))) {
                // A parameter that names no data type, such as Double. A UDT definition's own member has no reading.
                JsonElement now = json(reading.getValue());
                out.add(TagRouteHandler.brief(value.sent()) + " was not kept: the gateway reads "
                    + (now.isJsonNull() ? "no value" : TagRouteHandler.brief(now)) + " for '" + value.at() + "'");
            }
        }
        return out;
    }

    private static boolean isOtherPlain(JsonElement sent, JsonElement read) {
        return isOther(sent, read) || sent instanceof JsonPrimitive mine && read instanceof JsonPrimitive theirs
            && (mine.isString() && theirs.isString() || mine.isBoolean() && theirs.isBoolean()) && !mine.equals(theirs);
    }

    /** Whether two settings say the same; one of an XML file is text, and a table can be the text of one. */
    private boolean isSame(JsonElement typedMine, JsonElement typedTheirs) {
        JsonElement sent = asJson(typedMine);
        JsonElement has = asJson(typedTheirs);
        if (sent.isJsonNull() || has.isJsonNull()) {
            return sent.isJsonNull() == has.isJsonNull()
                || isText && (isEmptyText(sent) || isEmptyText(has));
        }
        if (sent instanceof JsonArray mine && has instanceof JsonArray theirs) {
            boolean same = mine.size() == theirs.size();
            for (int i = 0; i < mine.size() && same; i++) {
                same = isSame(mine.get(i), theirs.get(i));
            }
            return same;
        }
        if (sent instanceof JsonObject mine && has instanceof JsonObject theirs) {
            // An XML file writes out what an alarm or a script has by default, and a table's columns by another type name.
            boolean loosely = isText && (mine.has("eventid") || mine.has("name") && theirs.has("name"));
            return mine.entrySet().stream().allMatch(each -> theirs.has(each.getKey())
                ? isSame(each.getValue(), theirs.get(each.getKey())) : loosely)
                && (loosely || theirs.keySet().stream().allMatch(mine::has));
        }
        if (!(sent instanceof JsonPrimitive mine) || !(has instanceof JsonPrimitive theirs)) {
            return false;
        }
        return theirs.isNumber() && !mine.isBoolean() && isNumber(mine) ? !isOther(mine, theirs)
            : mine.getAsString().equals(theirs.getAsString());
    }

    /** -964,810,949 and 1,000.5, as an XML export writes the value of a member. */
    private static final Pattern GROUPED = Pattern.compile("-?\\d{1,3}(,\\d{3})+(\\.\\d+)?");

    private static boolean isEmptyText(JsonElement value) {
        // "null" is how an XML file has a Document without a value, and also that text.
        return value instanceof JsonPrimitive text && text.isString()
            && (text.getAsString().isEmpty() || "null".equals(text.getAsString()));
    }

    private JsonElement asJson(JsonElement value) {
        if (value instanceof JsonPrimitive text && text.isString()
            && (text.getAsString().startsWith("{") || isText && text.getAsString().startsWith("["))) {
            JsonElement read = parsed(text.getAsString());
            return read.isJsonNull() ? value : read;
        }
        return value;
    }

    private static boolean isNumber(JsonPrimitive value) {
        try {
            ValueTypes.asNumber(value.getAsString());
            return true;
        } catch (NumberFormatException e) {
            return false;
        }
    }

    /** The text of one, as a tag's configuration has it. */
    static boolean isTable(JsonElement value) {
        return value instanceof JsonPrimitive text && text.isString() && text.getAsString().startsWith("{\"columns\"");
    }

    static JsonElement parsed(String text) {
        try {
            return JsonParser.parseString(text);
        } catch (JsonParseException e) {
            return JsonNull.INSTANCE;
        }
    }

    /** A reading as a configuration writes it: an array as a list, a date as its milliseconds. */
    static JsonElement json(Object value) {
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

    static String key(TagPath path) {
        return lower(path.toStringFull());
    }

    static TagPath childPath(TagPath parent, String name) {
        return parse(parent.toStringFull() + (parent.toStringPartial().isEmpty() ? "" : "/") + name);
    }

    /** The tags' own configurations, with everything under them if {@code recursive}, by {@link #key}; without those that are not there. */
    static Map<String, JsonObject> stored(TagProvider provider, Collection<TagPath> paths, boolean recursive) throws Exception {
        Map<String, JsonObject> out = new HashMap<>();
        for (TagConfigurationModel model : TagRouteHandler.fetchAll(provider, paths, recursive, true)) {
            JsonObject config = config(model);
            if (config != null) {
                out.put(key(model.getPath()), config);
            }
        }
        return out;
    }

    static JsonObject config(TagConfigurationModel model) throws Exception {
        String json = model == null ? null : TagRouteHandler.toJson(model);
        return json == null || TagRouteHandler.isUnknown(json) ? null : parseObject(json);
    }

    static String text(JsonElement element) {
        return element instanceof JsonPrimitive primitive ? primitive.getAsString() : null;
    }

    /** Fills in, for the check only, the data types that the UDT definitions on the gateway give an instance's values. */
    private static final class Definitions {
        private static final Set<String> JUDGED = Set.of("Int1", "Int2", "Int4", "Int8", "Float4", "Float8", "Boolean", "DateTime");
        private static final Pattern PARAMETER = Pattern.compile("\\{([^{}]+)}");
        private final TagProvider provider;
        private final CollisionPolicy policy;
        private final Map<String, JsonObject> read = new HashMap<>();
        /** Of the tags that a merge gives a value: the types and the sources that they have. */
        private Readings there;
        /** Look whether an instance is there, which takes a read for each, and where a merge's tags have their values from. */
        private boolean isThorough;

        Definitions(TagProvider provider, CollisionPolicy policy) {
            this.provider = provider;
            this.policy = policy;
        }

        JsonObject fillIn(JsonObject document, TagPath base) throws Exception {
            JsonObject root = named(document);
            if (policy == CollisionPolicy.MergeOverwrite) {
                List<String> paths = new ArrayList<>();
                (isTag(root) ? List.of(root) : children(root)).forEach(each -> addUntyped(each, base, paths));
                there = Readings.of(provider, paths);
            }
            return isTag(root) ? tag(root, base, null, null) : withChildren(root, base, null, null);
        }

        private void addUntyped(JsonObject typed, TagPath parent, List<String> out) {
            JsonObject tag = named(typed);
            TagPath at = nameIn(tag) == null ? null : childPath(parent, nameIn(tag));
            if (at != null && !tag.has("dataType") && tag.has("value")) {
                out.add(at.toStringFull() + ".DataType");
                if (isThorough) {
                    out.add(at.toStringFull() + ".ValueSource");
                }
            }
            if (at != null) {
                children(tag).forEach(each -> addUntyped(each, at, out));
            }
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
            if (at == null || !isAsked(tag)) {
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
            if (tag.has("value") && !(tag.get("dataType") instanceof JsonPrimitive)) {
                // A merge gives a value to the tag that is there.
                String type = there == null ? null : there.text(at.toStringFull() + ".DataType");
                String source = type == null ? null : there.text(at.toStringFull() + ".ValueSource");
                if (type == null && definition != null && read(definition).has("tagType")) {
                    source = text(read(definition).get("valueSource"));
                    type = dataType(tag.get("dataType") instanceof JsonObject binding ? binding : read(definition).get("dataType"), parameters);
                }
                if (type != null) {
                    tag.addProperty(TagRouteHandler.BROUGHT_TO, type);
                }
                if (source != null && !tag.has("valueSource")) {
                    tag.addProperty("valueSource", source);
                }
            }
            return withChildren(tag, at, definition, given);
        }

        /** Whether the write makes it from the document alone: what is there already can have data types of its own. */
        private boolean isMadeAnew(TagPath at) throws Exception {
            return !isThorough || policy == CollisionPolicy.Overwrite || policy == CollisionPolicy.Rename || !isThere(provider, at);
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
            return JUDGED.stream().filter(type::equalsIgnoreCase).findFirst().orElse(null);
        }
    }
}
