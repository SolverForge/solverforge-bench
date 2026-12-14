// JSPLIB job-shop scheduling on the optimaru engine, compiled from the pinned
// open-source sdist and solved on this machine.
//
// optimaru ships no job-shop use case, so this is a model on the engine's
// sequence shape, the way its use cases are built (docs/extending.md): one
// list per machine holding that machine's operations in processing order.
// Start times follow from the lists: each operation starts when both its job
// predecessor and its machine predecessor have finished, and the makespan is
// the latest finish.
//
//   hard  operations a cycle of job and machine order leaves unschedulable
//   hard  operations in a list other than their machine's
//   soft  makespan
//
// The lists may only hold their machine's operations, so the moves stay
// inside one list: the engine's 2-opt (reverse a run on one machine), plus a
// relocate and a swap within one machine list. The engine's cross-list
// relocate, swap, Or-opt, tail swap and CROSS-exchange are off, since every
// such move breaks the machine rule. The construction is the engine's
// cheapest insertion restricted the same way: each operation, in instance
// order, at the cheapest position of its own machine's list. Everything else
// (late acceptance, the move table, the limits) is the engine's default
// `optimaru::Settings`, one search on one thread.
//
// stdin:  the shared job-shop instance document (instance_json.py)
// argv:   <time_limit_seconds> | --version
// stdout: {"operations": [{job_id, op_index, machine_id, start, duration}, ...], ...}

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <deque>
#include <exception>
#include <iostream>
#include <iterator>
#include <memory>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

#include <boost/json.hpp>
#include <boost/json/src.hpp>

#include "optimaru/construct/construction.hpp"
#include "optimaru/score/constraint_assembly.hpp"
#include "optimaru/score/decomposed_objective.hpp"
#include "optimaru/search/operators.hpp"
#include "optimaru/settings.hpp"
#include "optimaru/solver.hpp"

namespace json = boost::json;

namespace jssp {

struct Shop {
    int machine_count = 0;
    std::vector<int> job, op_index, machine, duration;
    std::vector<int> job_previous;            // previous operation of the job, -1 = first
    std::vector<std::vector<int>> sequence;   // per machine: operations in processing order
    int operation_count() const { return static_cast<int>(job.size()); }
};

}  // namespace jssp

template <>
struct optimaru::SolutionTraits<jssp::Shop> {
    static constexpr optimaru::Shape shape = optimaru::Shape::Sequence;
    static int list_count(const jssp::Shop& s) { return s.machine_count; }
    static int element_count(const jssp::Shop& s) { return s.operation_count(); }
    static int list_size(const jssp::Shop& s, int list) {
        return static_cast<int>(s.sequence[static_cast<std::size_t>(list)].size());
    }
    static int element_at(const jssp::Shop& s, int list, int position) {
        return s.sequence[static_cast<std::size_t>(list)][static_cast<std::size_t>(position)];
    }
    static void insert_element(jssp::Shop& s, int list, int position, int element) {
        auto& sequence = s.sequence[static_cast<std::size_t>(list)];
        sequence.insert(sequence.begin() + position, element);
    }
    static int remove_element(jssp::Shop& s, int list, int position) {
        auto& sequence = s.sequence[static_cast<std::size_t>(list)];
        const int element = sequence[static_cast<std::size_t>(position)];
        sequence.erase(sequence.begin() + position);
        return element;
    }
    static void reverse_segment(jssp::Shop& s, int list, int first, int last) {
        auto& sequence = s.sequence[static_cast<std::size_t>(list)];
        std::reverse(sequence.begin() + first, sequence.begin() + last + 1);
    }
};

namespace jssp {

struct Schedule {
    std::vector<std::int64_t> start;
    std::vector<bool> scheduled;
    std::int64_t makespan = 0;
    std::int64_t unschedulable = 0;
};

// Earliest starts along the job and machine orders (Kahn's algorithm over
// both precedence chains); an operation in no list or on a cycle is left
// unscheduled.
Schedule Evaluate(const Shop& shop, const std::vector<std::vector<int>>& lists) {
    const int n = shop.operation_count();
    std::vector<int> machine_previous(static_cast<std::size_t>(n), -1);
    std::vector<int> machine_next(static_cast<std::size_t>(n), -1);
    std::vector<bool> placed(static_cast<std::size_t>(n), false);
    for (const std::vector<int>& list : lists) {
        for (std::size_t k = 0; k < list.size(); ++k) {
            const int op = list[k];
            placed[static_cast<std::size_t>(op)] = true;
            if (k > 0) machine_previous[static_cast<std::size_t>(op)] = list[k - 1];
            if (k + 1 < list.size()) machine_next[static_cast<std::size_t>(op)] = list[k + 1];
        }
    }
    std::vector<int> job_next(static_cast<std::size_t>(n), -1);
    for (int op = 0; op < n; ++op) {
        const int previous = shop.job_previous[static_cast<std::size_t>(op)];
        if (previous >= 0) job_next[static_cast<std::size_t>(previous)] = op;
    }
    std::vector<int> indegree(static_cast<std::size_t>(n), 0);
    for (int op = 0; op < n; ++op) {
        if (!placed[static_cast<std::size_t>(op)]) continue;
        if (shop.job_previous[static_cast<std::size_t>(op)] >= 0) ++indegree[static_cast<std::size_t>(op)];
        if (machine_previous[static_cast<std::size_t>(op)] >= 0) ++indegree[static_cast<std::size_t>(op)];
    }
    Schedule schedule;
    schedule.start.assign(static_cast<std::size_t>(n), 0);
    schedule.scheduled.assign(static_cast<std::size_t>(n), false);
    std::vector<std::int64_t> earliest(static_cast<std::size_t>(n), 0);
    std::deque<int> ready;
    for (int op = 0; op < n; ++op)
        if (placed[static_cast<std::size_t>(op)] && indegree[static_cast<std::size_t>(op)] == 0)
            ready.push_back(op);
    std::int64_t processed = 0;
    while (!ready.empty()) {
        const int op = ready.front();
        ready.pop_front();
        ++processed;
        const std::size_t i = static_cast<std::size_t>(op);
        schedule.start[i] = earliest[i];
        schedule.scheduled[i] = true;
        const std::int64_t finish = earliest[i] + shop.duration[i];
        schedule.makespan = std::max(schedule.makespan, finish);
        for (const int next : {job_next[i], machine_next[i]}) {
            if (next < 0 || !placed[static_cast<std::size_t>(next)]) continue;
            const std::size_t j = static_cast<std::size_t>(next);
            earliest[j] = std::max(earliest[j], finish);
            if (--indegree[j] == 0) ready.push_back(next);
        }
    }
    schedule.unschedulable = n - processed;
    return schedule;
}

// The lists as the objective last saw them, and their evaluation, shared by
// the two global constraints below so that one change is evaluated once.
struct SharedEvaluation {
    explicit SharedEvaluation(const Shop* shop) : shop_(shop) {}
    void Reset(const std::vector<std::vector<int>>& members) {
        lists_ = members;
        dirty_ = true;
    }
    void Changed(int unit, const std::vector<int>& members) {
        lists_[static_cast<std::size_t>(unit)] = members;
        dirty_ = true;
    }
    const Schedule& Current() {
        if (dirty_) {
            schedule_ = Evaluate(*shop_, lists_);
            dirty_ = false;
        }
        return schedule_;
    }

private:
    const Shop* shop_;
    std::vector<std::vector<int>> lists_;
    Schedule schedule_;
    bool dirty_ = true;
};

using Shared = std::shared_ptr<SharedEvaluation>;

struct ScheduleConstraint : optimaru::GlobalConstraint<Shop> {
    ScheduleConstraint(std::string name, optimaru::Level level, Shared shared)
        : GlobalConstraint(std::move(name), 1.0, level), shared_(std::move(shared)) {}
    void reset(const Shop&, const std::vector<std::vector<int>>& members_per_unit) override {
        shared_->Reset(members_per_unit);
    }
    void on_unit_changed(const Shop&, int unit, const std::vector<int>& members) override {
        shared_->Changed(unit, members);
    }

protected:
    Shared shared_;
};

// Operations a cycle (or a missing placement) leaves without a start.
struct UnschedulableOperations final : ScheduleConstraint {
    explicit UnschedulableOperations(Shared shared)
        : ScheduleConstraint("unschedulableOperations", optimaru::Level::Hard, std::move(shared)) {}
    double cost() const override { return static_cast<double>(shared_->Current().unschedulable); }
};

struct Makespan final : ScheduleConstraint {
    explicit Makespan(Shared shared)
        : ScheduleConstraint("makespan", optimaru::Level::Soft, std::move(shared)) {}
    double cost() const override { return static_cast<double>(shared_->Current().makespan); }
};

// Operations in a list other than their own machine's.
struct WrongMachine final : optimaru::UnitConstraint<Shop> {
    explicit WrongMachine(const Shop* shop)
        : UnitConstraint("wrongMachine", 1.0, optimaru::Level::Hard), shop_(shop) {}
    double cost(const Shop&, int unit, const std::vector<int>& members) const override {
        double wrong = 0;
        for (const int op : members)
            if (shop_->machine[static_cast<std::size_t>(op)] != unit) wrong += 1;
        return wrong;
    }

private:
    const Shop* shop_;
};

// Move one operation to another position of its own machine's list.
class RelocateWithinMachine final : public optimaru::MoveOperator<Shop> {
public:
    const char* name() const override { return "relocateWithinMachine"; }
    bool apply(optimaru::OperatorContext<Shop>& ctx, std::mt19937_64& rng,
               std::vector<int>& elements) override {
        const Shop& shop = ctx.editor.solution();
        const int n = shop.operation_count();
        if (n == 0) return false;
        const int op = static_cast<int>(rng() % static_cast<std::uint64_t>(n));
        const int list = ctx.element_list[static_cast<std::size_t>(op)];
        if (list < 0) return false;
        const int size = static_cast<int>(shop.sequence[static_cast<std::size_t>(list)].size());
        if (size < 2) return false;
        const int from = ctx.element_position[static_cast<std::size_t>(op)];
        int to = static_cast<int>(rng() % static_cast<std::uint64_t>(size - 1));
        if (to >= from) ++to;
        ctx.editor.begin_batch();
        ctx.editor.remove(list, from);
        ctx.editor.insert(list, to, op);
        ctx.editor.end_batch();
        list_ = list;
        from_ = from;
        to_ = to;
        element_ = op;
        elements.push_back(op);
        return true;
    }
    void undo_last(optimaru::OperatorContext<Shop>& ctx) override {
        ctx.editor.begin_batch();
        ctx.editor.remove(list_, to_);
        ctx.editor.insert(list_, from_, element_);
        ctx.editor.end_batch();
    }

private:
    int list_ = -1, from_ = -1, to_ = -1, element_ = -1;
};

// Exchange two operations of one machine's list.
class SwapWithinMachine final : public optimaru::MoveOperator<Shop> {
public:
    const char* name() const override { return "swapWithinMachine"; }
    bool apply(optimaru::OperatorContext<Shop>& ctx, std::mt19937_64& rng,
               std::vector<int>& elements) override {
        const Shop& shop = ctx.editor.solution();
        if (shop.machine_count == 0) return false;
        const int list = static_cast<int>(rng() % static_cast<std::uint64_t>(shop.machine_count));
        const auto& sequence = shop.sequence[static_cast<std::size_t>(list)];
        const int size = static_cast<int>(sequence.size());
        if (size < 2) return false;
        int a = static_cast<int>(rng() % static_cast<std::uint64_t>(size));
        int b = static_cast<int>(rng() % static_cast<std::uint64_t>(size - 1));
        if (b >= a) ++b;
        if (a > b) std::swap(a, b);
        Exchange(ctx, list, a, b);
        list_ = list;
        first_ = a;
        second_ = b;
        elements.push_back(sequence[static_cast<std::size_t>(a)]);
        elements.push_back(sequence[static_cast<std::size_t>(b)]);
        return true;
    }
    void undo_last(optimaru::OperatorContext<Shop>& ctx) override {
        Exchange(ctx, list_, first_, second_);
    }

private:
    static void Exchange(optimaru::OperatorContext<Shop>& ctx, int list, int a, int b) {
        ctx.editor.begin_batch();
        const int later = ctx.editor.remove(list, b);
        const int earlier = ctx.editor.remove(list, a);
        ctx.editor.insert(list, a, later);
        ctx.editor.insert(list, b, earlier);
        ctx.editor.end_batch();
    }
    int list_ = -1, first_ = -1, second_ = -1;
};

// The engine's cheapest insertion with each operation's lists restricted to
// its own machine: in instance order, the position of that list with the
// best score at that point.
void ConstructWithinMachines(optimaru::Editor<Shop>& editor, const optimaru::ConstructionSettings&,
                             std::uint64_t) {
    const Shop& shop = editor.solution();
    const int n = shop.operation_count();
    std::vector<bool> placed(static_cast<std::size_t>(n), false);
    for (const auto& list : shop.sequence)
        for (const int op : list) placed[static_cast<std::size_t>(op)] = true;
    for (int op = 0; op < n; ++op) {
        if (placed[static_cast<std::size_t>(op)]) continue;
        const int list = shop.machine[static_cast<std::size_t>(op)];
        const int size = static_cast<int>(shop.sequence[static_cast<std::size_t>(list)].size());
        int best_position = size;
        optimaru::Score best_score{};
        bool have_best = false;
        for (int position = 0; position <= size; ++position) {
            editor.insert(list, position, op);
            const optimaru::Score score = editor.score();
            editor.remove(list, position);
            if (!have_best || score > best_score) {
                best_score = score;
                best_position = position;
                have_best = true;
            }
        }
        editor.insert(list, best_position, op);
    }
}

}  // namespace jssp

namespace {

std::int64_t AsInt(const json::value& value) {
    if (value.is_int64()) return value.as_int64();
    if (value.is_uint64()) return static_cast<std::int64_t>(value.as_uint64());
    if (value.is_double()) return static_cast<std::int64_t>(std::llround(value.as_double()));
    throw std::runtime_error("expected a numeric JSON value");
}

jssp::Shop ParseInput(const std::string& input) {
    const json::object root = json::parse(input).as_object();
    jssp::Shop shop;
    shop.machine_count = static_cast<int>(AsInt(root.at("num_machines")));
    const int job_count = static_cast<int>(AsInt(root.at("num_jobs")));
    std::vector<std::vector<std::pair<int, int>>> by_job(static_cast<std::size_t>(job_count));
    for (const json::value& op_value : root.at("operations").as_array()) {
        const json::object& op = op_value.as_object();
        const int id = shop.operation_count();
        const int job = static_cast<int>(AsInt(op.at("job_id")));
        const int machine = static_cast<int>(AsInt(op.at("machine_id")));
        if (job < 0 || job >= job_count) throw std::runtime_error("job_id out of range");
        if (machine < 0 || machine >= shop.machine_count) throw std::runtime_error("machine_id out of range");
        shop.job.push_back(job);
        shop.op_index.push_back(static_cast<int>(AsInt(op.at("op_index"))));
        shop.machine.push_back(machine);
        shop.duration.push_back(static_cast<int>(AsInt(op.at("duration"))));
        by_job[static_cast<std::size_t>(job)].emplace_back(shop.op_index.back(), id);
    }
    shop.job_previous.assign(shop.job.size(), -1);
    for (auto& ops : by_job) {
        std::sort(ops.begin(), ops.end());
        for (std::size_t k = 1; k < ops.size(); ++k)
            shop.job_previous[static_cast<std::size_t>(ops[k].second)] = ops[k - 1].second;
    }
    shop.sequence.assign(static_cast<std::size_t>(shop.machine_count), {});
    return shop;
}

json::object Solve(jssp::Shop& shop, int time_limit_seconds) {
    std::int64_t prefilled = 0;
    for (const auto& list : shop.sequence) prefilled += static_cast<std::int64_t>(list.size());
    json::object witness;
    witness["adapter_hint_count"] = 0;
    witness["preliminary_solve_count"] = 0;
    witness["fallback_solution_enabled"] = false;
    witness["preassigned_scalar_variables"] = 0;
    witness["prefilled_list_variables"] = prefilled;
    witness["parallel_solver_count"] = 1;

    const auto shared = std::make_shared<jssp::SharedEvaluation>(&shop);
    optimaru::DecomposedObjective<jssp::Shop> objective;
    optimaru::ConstraintAssembly<jssp::Shop>()
            .emplace<jssp::UnschedulableOperations>(shared)
            .emplace<jssp::WrongMachine>(&shop)
            .emplace<jssp::Makespan>(shared)
            .into(objective);

    optimaru::Settings settings;
    settings.stop.time_limit = std::chrono::seconds(time_limit_seconds);
    settings.moves.relocate_weight = 0.0;
    settings.moves.list_swap_weight = 0.0;
    settings.moves.or_opt_weight = 0.0;
    settings.moves.tail_swap_weight = 0.0;
    settings.moves.cross_exchange_weight = 0.0;

    optimaru::Solver<jssp::Shop> solver(settings);
    solver.set_construction(jssp::ConstructWithinMachines);
    solver.add_move_operator(std::make_unique<jssp::RelocateWithinMachine>());
    solver.add_move_operator(std::make_unique<jssp::SwapWithinMachine>());
    const optimaru::Score reported = solver.solve(shop, objective);

    const jssp::Schedule schedule = jssp::Evaluate(shop, shop.sequence);
    std::int64_t wrong_machine = 0;
    for (std::size_t m = 0; m < shop.sequence.size(); ++m)
        for (const int op : shop.sequence[m])
            if (shop.machine[static_cast<std::size_t>(op)] != static_cast<int>(m)) ++wrong_machine;
    const std::int64_t hard = schedule.unschedulable + wrong_machine;

    json::array operations;
    for (int op = 0; op < shop.operation_count(); ++op) {
        const std::size_t i = static_cast<std::size_t>(op);
        if (!schedule.scheduled[i]) continue;
        json::object row;
        row["job_id"] = shop.job[i];
        row["op_index"] = shop.op_index[i];
        row["machine_id"] = shop.machine[i];
        row["start"] = schedule.start[i];
        row["duration"] = shop.duration[i];
        operations.emplace_back(std::move(row));
    }
    json::object output;
    output["operations"] = std::move(operations);
    output["reported_makespan"] = static_cast<std::int64_t>(std::llround(-reported.soft));
    output["fresh_makespan"] = schedule.makespan;
    output["reported_hard"] = reported.hard;
    output["hard_violations"] = hard;
    output["feasible"] = hard == 0;
    output["fair_start_witness"] = std::move(witness);
    return output;
}

}  // namespace

int main(int argc, char* argv[]) {
    if (argc == 2 && std::string(argv[1]) == "--version") {
        std::cout << OPTIMARU_ENGINE_VERSION << '\n';
        return EXIT_SUCCESS;
    }
    try {
        if (argc != 2) throw std::runtime_error("usage: job_shop_scheduling_optimaru <time_limit_seconds>");
        const int time_limit_seconds = std::stoi(argv[1]);
        const std::string input((std::istreambuf_iterator<char>(std::cin)),
                                std::istreambuf_iterator<char>());
        jssp::Shop shop = ParseInput(input);
        std::cout << json::serialize(Solve(shop, time_limit_seconds)) << '\n';
        return EXIT_SUCCESS;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return EXIT_FAILURE;
    }
}
