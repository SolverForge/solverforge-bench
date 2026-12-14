// INRC-II nurse rostering on optimaru's own employee-scheduling use case
// (optimaru.employee_scheduling), compiled from the pinned open-source sdist
// and solved on this machine.
//
// Each demanded (day, shift type, skill) position up to its optimal staffing
// is one shift of the use case; a nurse is an employee. The roster is solved
// by the use case's solver (skill-aware construction, guided change/swap,
// employee window and repair moves, ruin & recreate) through its
// plugin-calculator path, the one `optimaru.employee_scheduling.solve` takes.
// Optional positions may stay empty, so the solver runs with
// `employee_unassign_moves` on: the setting the use case documents for
// optional coverage slots. Everything else is the default configuration.
//
// The constraint assembly states the benchmark's INRC-II model exactly (the
// same terms and weights as validation.py and the other adapters):
//
//   hard  minimum coverage: an empty minimum position      1 each
//   hard  two positions of one nurse on one day             1 per pair
//   hard  a position whose skill the nurse lacks            1 each
//   hard  forbidden succession from the history's last shift on day 0
//   hard  forbidden succession between adjacent days        1 per pair
//   soft  optimal coverage: an empty optional position     30 each
//   soft  shift-off requests                               10 each
//   soft  per nurse: total assignments (20), consecutive working days and
//         days off (30), consecutive same shift type (15), complete
//         weekends (30), working weekends (30), history included
//
// stdin:  the shared employee-scheduling instance document (instance_json.py)
// argv:   <time_limit_seconds> | --version
// stdout: {"assignments": [[{nurse, day, shiftType, skill}, ...] per week], "cost": int, ...}

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <iterator>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include <boost/json.hpp>
#include <boost/json/src.hpp>

#include "es/constraints.hpp"
#include "es/model/domain.hpp"
#include "es/solver.hpp"

namespace json = boost::json;

namespace {

const char* const kDays[] = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"};
constexpr std::uint64_t kAnyShiftType = ~std::uint64_t{0};

struct Nurse {
    std::string id;
    std::vector<bool> skills;
    int min_assignments = 0, max_assignments = 0;
    int min_consecutive_working = 0, max_consecutive_working = 0;
    int min_consecutive_off = 0, max_consecutive_off = 0;
    int max_working_weekends = 0;
    bool complete_weekends = false;
    int history_assignments = 0, history_working_weekends = 0;
    std::optional<int> history_last_shift_type;
    int history_consecutive_assignments = 0, history_consecutive_working = 0,
        history_consecutive_off = 0;
};

struct Position {
    int week = 0, day = 0, global_day = 0, shift_type = 0, skill = 0;
    bool minimum = false;
    std::vector<bool> forbidden_predecessor;  // by shift type
    std::vector<int> shift_off_nurses;         // one entry per matching request
};

struct NrpData {
    int total_days = 0;
    int shift_type_count = 0;
    std::vector<int> shift_type_min_consecutive, shift_type_max_consecutive;
    std::vector<Nurse> nurses;
    std::vector<Position> positions;
    std::vector<std::string> skill_names, shift_type_names;

    bool LacksSkill(int n, int p) const {
        const std::vector<bool>& skills = nurses[n].skills;
        const int skill = positions[p].skill;
        return skill >= static_cast<int>(skills.size()) || !skills[skill];
    }
    bool InitialForbidden(int n, int p) const {
        const Position& position = positions[p];
        const std::optional<int>& last = nurses[n].history_last_shift_type;
        return position.global_day == 0 && last.has_value() &&
               position.forbidden_predecessor[*last];
    }
    bool AdjacentForbidden(int a, int b) const {
        const Position& pa = positions[a];
        const Position& pb = positions[b];
        if (std::abs(pa.global_day - pb.global_day) != 1) return false;
        const Position& previous = pa.global_day < pb.global_day ? pa : pb;
        const Position& next = pa.global_day < pb.global_day ? pb : pa;
        return next.forbidden_predecessor[previous.shift_type];
    }
    int ShiftOffRequests(int n, int p) const {
        int count = 0;
        for (int requester : positions[p].shift_off_nurses)
            if (requester == n) ++count;
        return count;
    }

    static int ClosedBoundsCost(int length, int min_length, int max_length, int weight) {
        if (length == 0) return 0;
        int cost = 0;
        if (length < min_length) cost += weight * (min_length - length);
        if (length > max_length) cost += weight * (length - max_length);
        return cost;
    }
    static int RunBoundsCost(const std::vector<bool>& active, bool history_active,
                             int history_length, int min_length, int max_length, int weight) {
        int cost = 0;
        int run = history_active ? history_length : 0;
        for (const bool on : active) {
            if (on) {
                ++run;
            } else {
                cost += ClosedBoundsCost(run, min_length, max_length, weight);
                run = 0;
            }
        }
        if (run > max_length) cost += weight * (run - max_length);
        return cost;
    }

    // The per-nurse soft penalty over the nurse's assigned positions.
    int NurseSoftPenalty(int n, const std::vector<int>& members) const {
        const Nurse& nurse = nurses[n];
        int cost = 0;
        const int total = nurse.history_assignments + static_cast<int>(members.size());
        if (total < nurse.min_assignments) {
            cost += 20 * (nurse.min_assignments - total);
        } else if (total > nurse.max_assignments) {
            cost += 20 * (total - nurse.max_assignments);
        }
        std::vector<bool> works(total_days, false);
        std::vector<int> type_by_day(total_days, -1);
        for (const int p : members) {
            const Position& position = positions[p];
            const int day = position.global_day;
            if (day < 0 || day >= total_days) continue;
            works[day] = true;
            if (type_by_day[day] < 0 || position.shift_type < type_by_day[day])
                type_by_day[day] = position.shift_type;
        }
        const bool worked_before = nurse.history_last_shift_type.has_value();
        cost += RunBoundsCost(works, worked_before, nurse.history_consecutive_working,
                              nurse.min_consecutive_working, nurse.max_consecutive_working, 30);
        std::vector<bool> off(total_days);
        for (int day = 0; day < total_days; ++day) off[day] = !works[day];
        cost += RunBoundsCost(off, !worked_before, nurse.history_consecutive_off,
                              nurse.min_consecutive_off, nurse.max_consecutive_off, 30);
        for (int type = 0; type < shift_type_count; ++type) {
            std::vector<bool> on_type(total_days);
            for (int day = 0; day < total_days; ++day) on_type[day] = type_by_day[day] == type;
            const bool history_on_type = worked_before && *nurse.history_last_shift_type == type;
            cost += RunBoundsCost(on_type, history_on_type, nurse.history_consecutive_assignments,
                                  shift_type_min_consecutive[type],
                                  shift_type_max_consecutive[type], 15);
        }
        int weekends = nurse.history_working_weekends;
        for (int week = 0; week < total_days / 7; ++week) {
            const bool saturday = works[week * 7 + 5];
            const bool sunday = works[week * 7 + 6];
            if (saturday || sunday) ++weekends;
            if (nurse.complete_weekends && saturday != sunday) cost += 30;
        }
        if (weekends > nurse.max_working_weekends)
            cost += 30 * (weekends - nurse.max_working_weekends);
        return cost;
    }
};

using Data = std::shared_ptr<const NrpData>;

struct PerMemberCost : es::EsUnitConstraint {
    PerMemberCost(std::string name, double weight, optimaru::Level level, Data data)
        : UnitConstraint(std::move(name), weight, level), data_(std::move(data)) {}
    virtual double Term(int nurse, int position) const = 0;
    double cost(const es::EmployeeSchedule&, int unit,
                const std::vector<int>& members) const override {
        double total = 0;
        for (const int p : members) total += Term(unit, p);
        return total;
    }
    bool supports_delta() const override { return true; }
    double delta_cost(const es::EmployeeSchedule&, int unit, const std::vector<int>&,
                      int entity) const override {
        return Term(unit, entity);
    }

protected:
    Data data_;
};

struct RequiredSkill final : PerMemberCost {
    explicit RequiredSkill(Data data)
        : PerMemberCost("nrpRequiredSkill", 1.0, optimaru::Level::Hard, std::move(data)) {}
    double Term(int n, int p) const override { return data_->LacksSkill(n, p) ? 1.0 : 0.0; }
};

struct InitialForbiddenSuccession final : PerMemberCost {
    explicit InitialForbiddenSuccession(Data data)
        : PerMemberCost("nrpInitialForbiddenSuccession", 1.0, optimaru::Level::Hard,
                        std::move(data)) {}
    double Term(int n, int p) const override { return data_->InitialForbidden(n, p) ? 1.0 : 0.0; }
};

struct ShiftOffRequests final : PerMemberCost {
    explicit ShiftOffRequests(Data data)
        : PerMemberCost("nrpShiftOffRequests", 10.0, optimaru::Level::Soft, std::move(data)) {}
    double Term(int n, int p) const override {
        return static_cast<double>(data_->ShiftOffRequests(n, p));
    }
};

// A cost that is a sum over pairs of one nurse's positions.
struct PairCost : es::EsUnitConstraint {
    PairCost(std::string name, Data data)
        : UnitConstraint(std::move(name), 1.0, optimaru::Level::Hard), data_(std::move(data)) {}
    virtual bool Pair(int a, int b) const = 0;
    double cost(const es::EmployeeSchedule&, int,
                const std::vector<int>& members) const override {
        double pairs = 0;
        for (std::size_t a = 0; a < members.size(); ++a)
            for (std::size_t b = a + 1; b < members.size(); ++b)
                if (Pair(members[a], members[b])) pairs += 1;
        return pairs;
    }
    bool supports_delta() const override { return true; }
    double delta_cost(const es::EmployeeSchedule&, int, const std::vector<int>& members,
                      int entity) const override {
        double pairs = 0;
        for (const int other : members)
            if (other != entity && Pair(entity, other)) pairs += 1;
        return pairs;
    }

protected:
    Data data_;
};

struct OneShiftPerDay final : PairCost {
    explicit OneShiftPerDay(Data data) : PairCost("nrpOneShiftPerDay", std::move(data)) {}
    bool Pair(int a, int b) const override {
        return data_->positions[a].global_day == data_->positions[b].global_day;
    }
};

struct AdjacentForbiddenSuccession final : PairCost {
    explicit AdjacentForbiddenSuccession(Data data)
        : PairCost("nrpAdjacentForbiddenSuccession", std::move(data)) {}
    bool Pair(int a, int b) const override { return data_->AdjacentForbidden(a, b); }
};

// The nurse's contract and history terms; a nurse without a position is
// costed too (every unit is, empty or not).
struct NurseSoftConstraints final : es::EsUnitConstraint {
    explicit NurseSoftConstraints(Data data)
        : UnitConstraint("nrpNurseSoftConstraints", 1.0, optimaru::Level::Soft),
          data_(std::move(data)) {}
    double cost(const es::EmployeeSchedule&, int unit,
                const std::vector<int>& members) const override {
        return static_cast<double>(data_->NurseSoftPenalty(unit, members));
    }

private:
    Data data_;
};

// Empty positions: a minimum one on hard, an optional one on soft (weight 30).
struct EmptyPositions final : es::EsGlobalConstraint {
    EmptyPositions(std::string name, double weight, optimaru::Level level, bool minimum, Data data)
        : GlobalConstraint(std::move(name), weight, level), minimum_(minimum),
          data_(std::move(data)) {}
    void reset(const es::EmployeeSchedule&,
               const std::vector<std::vector<int>>& members_per_unit) override {
        total_ = 0;
        for (const Position& position : data_->positions)
            if (position.minimum == minimum_) ++total_;
        counts_.assign(members_per_unit.size(), 0);
        assigned_ = 0;
        for (std::size_t u = 0; u < members_per_unit.size(); ++u) {
            counts_[u] = Count(members_per_unit[u]);
            assigned_ += counts_[u];
        }
    }
    void on_unit_changed(const es::EmployeeSchedule&, int unit,
                         const std::vector<int>& members) override {
        const long count = Count(members);
        assigned_ += count - counts_[unit];
        counts_[unit] = count;
    }
    bool supports_member_change() const override { return true; }
    void on_member_changed(const es::EmployeeSchedule&, int unit, const std::vector<int>&,
                           int entity, bool joined) override {
        if (data_->positions[entity].minimum != minimum_) return;
        const long step = joined ? 1 : -1;
        counts_[unit] += step;
        assigned_ += step;
    }
    double cost() const override { return static_cast<double>(total_ - assigned_); }

private:
    long Count(const std::vector<int>& members) const {
        long count = 0;
        for (const int p : members)
            if (data_->positions[p].minimum == minimum_) ++count;
        return count;
    }
    bool minimum_;
    Data data_;
    std::vector<long> counts_;
    long total_ = 0;
    long assigned_ = 0;
};

std::int64_t AsInt(const json::value& value) {
    if (value.is_int64()) return value.as_int64();
    if (value.is_uint64()) return static_cast<std::int64_t>(value.as_uint64());
    if (value.is_double()) return static_cast<std::int64_t>(std::llround(value.as_double()));
    throw std::runtime_error("expected a numeric JSON value");
}

std::uint64_t AsUint(const json::value& value) {
    if (value.is_uint64()) return value.as_uint64();
    return static_cast<std::uint64_t>(AsInt(value));
}

struct Problem {
    std::shared_ptr<NrpData> data;
    es::EmployeeSchedule schedule;
};

Problem ParseInput(const std::string& input) {
    const json::object root = json::parse(input).as_object();
    Problem problem;
    problem.data = std::make_shared<NrpData>();
    NrpData& data = *problem.data;
    data.total_days = static_cast<int>(AsInt(root.at("num_weeks"))) * 7;
    for (const json::value& name : root.at("skill_names").as_array())
        data.skill_names.emplace_back(name.as_string().c_str());
    for (const json::value& name : root.at("shift_type_names").as_array())
        data.shift_type_names.emplace_back(name.as_string().c_str());
    for (const json::value& shift_type : root.at("shift_types").as_array()) {
        data.shift_type_min_consecutive.push_back(
                static_cast<int>(AsInt(shift_type.as_object().at("min_consecutive"))));
        data.shift_type_max_consecutive.push_back(
                static_cast<int>(AsInt(shift_type.as_object().at("max_consecutive"))));
    }
    data.shift_type_count = static_cast<int>(data.shift_type_min_consecutive.size());
    const json::array& contracts = root.at("contracts").as_array();
    for (const json::value& nurse_value : root.at("nurses").as_array()) {
        const json::object& nurse_json = nurse_value.as_object();
        Nurse nurse;
        nurse.id = nurse_json.at("id").as_string().c_str();
        nurse.skills.assign(data.skill_names.size(), false);
        for (const json::value& skill : nurse_json.at("skills").as_array())
            nurse.skills.at(static_cast<std::size_t>(AsInt(skill))) = true;
        const json::object& contract =
                contracts.at(static_cast<std::size_t>(AsInt(nurse_json.at("contract_idx")))).as_object();
        nurse.min_assignments = static_cast<int>(AsInt(contract.at("min_assignments")));
        nurse.max_assignments = static_cast<int>(AsInt(contract.at("max_assignments")));
        nurse.min_consecutive_working = static_cast<int>(AsInt(contract.at("min_consecutive_working")));
        nurse.max_consecutive_working = static_cast<int>(AsInt(contract.at("max_consecutive_working")));
        nurse.min_consecutive_off = static_cast<int>(AsInt(contract.at("min_consecutive_off")));
        nurse.max_consecutive_off = static_cast<int>(AsInt(contract.at("max_consecutive_off")));
        nurse.max_working_weekends = static_cast<int>(AsInt(contract.at("max_working_weekends")));
        nurse.complete_weekends = contract.at("complete_weekends").as_bool();
        data.nurses.push_back(std::move(nurse));
    }
    for (const json::value& history_value : root.at("nurse_history").as_array()) {
        const json::object& history = history_value.as_object();
        Nurse& nurse = data.nurses.at(static_cast<std::size_t>(AsInt(history.at("nurse_idx"))));
        nurse.history_assignments = static_cast<int>(AsInt(history.at("num_assignments")));
        nurse.history_working_weekends = static_cast<int>(AsInt(history.at("num_working_weekends")));
        const json::value& last = history.at("last_shift_type_idx");
        if (!last.is_null()) nurse.history_last_shift_type = static_cast<int>(AsInt(last));
        nurse.history_consecutive_assignments =
                static_cast<int>(AsInt(history.at("num_consecutive_assignments")));
        nurse.history_consecutive_working = static_cast<int>(AsInt(history.at("num_consecutive_working")));
        nurse.history_consecutive_off = static_cast<int>(AsInt(history.at("num_consecutive_off")));
    }
    std::vector<std::vector<bool>> forbidden_after(  // [preceding][succeeding]
            data.shift_type_count, std::vector<bool>(data.shift_type_count, false));
    for (const json::value& entry_value : root.at("forbidden").as_array()) {
        const json::object& entry = entry_value.as_object();
        const auto preceding = static_cast<std::size_t>(AsInt(entry.at("preceding")));
        for (const json::value& succeeding : entry.at("succeeding").as_array())
            forbidden_after.at(preceding).at(static_cast<std::size_t>(AsInt(succeeding))) = true;
    }
    struct Request {
        int nurse;
        int global_day;
        std::uint64_t shift_type;
    };
    std::vector<Request> requests;
    for (const json::value& request_value : root.at("shift_off_requests").as_array()) {
        const json::object& request = request_value.as_object();
        requests.push_back({static_cast<int>(AsInt(request.at("nurse_idx"))),
                            static_cast<int>(AsInt(request.at("global_day"))),
                            AsUint(request.at("shift_type_idx"))});
    }
    const std::int64_t slice = 1440 / std::max(1, data.shift_type_count);
    for (const json::value& shift_value : root.at("shifts").as_array()) {
        const json::object& shift = shift_value.as_object();
        Position position;
        position.week = static_cast<int>(AsInt(shift.at("week")));
        position.day = static_cast<int>(AsInt(shift.at("day")));
        position.global_day = position.week * 7 + position.day;
        position.shift_type = static_cast<int>(AsInt(shift.at("shift_type_idx")));
        position.skill = static_cast<int>(AsInt(shift.at("skill_idx")));
        position.minimum = shift.at("is_minimum").as_bool();
        position.forbidden_predecessor.assign(data.shift_type_count, false);
        for (int preceding = 0; preceding < data.shift_type_count; ++preceding)
            position.forbidden_predecessor[preceding] = forbidden_after[preceding][position.shift_type];
        for (const Request& request : requests) {
            if (request.global_day != position.global_day) continue;
            if (request.shift_type == kAnyShiftType ||
                request.shift_type == static_cast<std::uint64_t>(position.shift_type))
                position.shift_off_nurses.push_back(request.nurse);
        }
        // The use case's view of the position: one shift on its day, ordered
        // by shift type inside the day, with the position's skill.
        es::Shift row;
        row.id = "P" + std::to_string(problem.schedule.shifts.size());
        row.start = position.global_day * std::int64_t{1440} + position.shift_type * slice;
        row.end = row.start + slice;
        row.location = "ward";
        row.requiredSkill = data.skill_names.at(static_cast<std::size_t>(position.skill));
        row.employeeIndex = -1;
        problem.schedule.shifts.push_back(std::move(row));
        data.positions.push_back(std::move(position));
    }
    for (const Nurse& nurse : data.nurses) {
        es::Employee employee;
        employee.name = nurse.id;
        for (std::size_t k = 0; k < nurse.skills.size(); ++k)
            if (nurse.skills[k]) employee.skills.insert(data.skill_names[k]);
        problem.schedule.employees.push_back(std::move(employee));
    }
    return problem;
}

json::object Solve(Problem& problem, int time_limit_seconds) {
    es::EmployeeSchedule& schedule = problem.schedule;
    std::int64_t preassigned = 0;
    for (const es::Shift& shift : schedule.shifts)
        if (shift.employeeIndex >= 0) ++preassigned;
    json::object witness;
    witness["adapter_hint_count"] = 0;
    witness["preliminary_solve_count"] = 0;
    witness["fallback_solution_enabled"] = false;
    witness["preassigned_scalar_variables"] = preassigned;
    witness["prefilled_list_variables"] = 0;
    witness["parallel_solver_count"] = 1;

    const Data data = problem.data;
    es::DecomposedCalculator calculator;
    es::ConstraintAssembly()
            .emplace<EmptyPositions>("nrpMinimumCoverage", 1.0, optimaru::Level::Hard, true, data)
            .emplace<OneShiftPerDay>(data)
            .emplace<RequiredSkill>(data)
            .emplace<InitialForbiddenSuccession>(data)
            .emplace<AdjacentForbiddenSuccession>(data)
            .emplace<EmptyPositions>("nrpOptionalCoverage", 30.0, optimaru::Level::Soft, false, data)
            .emplace<ShiftOffRequests>(data)
            .emplace<NurseSoftConstraints>(data)
            .into(calculator);

    es::Solver::Config config;
    config.time_limit = std::chrono::seconds(time_limit_seconds);
    config.parallel_solver_count = 1;
    config.employee_unassign_moves = true;
    es::Solver(config).solve(schedule, calculator);

    // From scratch on the returned roster, independent of the search's cache.
    const std::size_t nurse_count = data->nurses.size();
    std::vector<std::vector<int>> by_nurse(nurse_count);
    std::int64_t hard = 0, soft = 0;
    for (std::size_t p = 0; p < schedule.shifts.size(); ++p) {
        const int n = schedule.shifts[p].employeeIndex;
        if (n < 0) {
            if (data->positions[p].minimum) {
                ++hard;
            } else {
                soft += 30;
            }
            continue;
        }
        by_nurse[static_cast<std::size_t>(n)].push_back(static_cast<int>(p));
    }
    json::array weekly;
    std::vector<json::array> weeks(static_cast<std::size_t>(data->total_days / 7));
    for (std::size_t n = 0; n < nurse_count; ++n) {
        const std::vector<int>& members = by_nurse[n];
        const int nurse = static_cast<int>(n);
        soft += data->NurseSoftPenalty(nurse, members);
        for (std::size_t i = 0; i < members.size(); ++i) {
            const int p = members[i];
            if (data->LacksSkill(nurse, p)) ++hard;
            if (data->InitialForbidden(nurse, p)) ++hard;
            soft += 10 * data->ShiftOffRequests(nurse, p);
            for (std::size_t j = i + 1; j < members.size(); ++j) {
                const int q = members[j];
                if (data->positions[p].global_day == data->positions[q].global_day) ++hard;
                if (data->AdjacentForbidden(p, q)) ++hard;
            }
            const Position& position = data->positions[p];
            json::object assignment;
            assignment["nurse"] = data->nurses[n].id;
            assignment["day"] = kDays[position.day];
            assignment["shiftType"] = data->shift_type_names.at(static_cast<std::size_t>(position.shift_type));
            assignment["skill"] = data->skill_names.at(static_cast<std::size_t>(position.skill));
            weeks.at(static_cast<std::size_t>(position.week)).emplace_back(std::move(assignment));
        }
    }
    for (json::array& week : weeks) weekly.emplace_back(std::move(week));

    json::object output;
    output["assignments"] = std::move(weekly);
    output["reported_cost"] = static_cast<std::int64_t>(std::llround(-schedule.score.soft));
    output["fresh_cost"] = soft;
    output["reported_score"] = schedule.score.str();
    output["fresh_score"] = std::to_string(-hard) + "hard/" + std::to_string(-soft) + "soft";
    output["hard_violations"] = hard;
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
        if (argc != 2) throw std::runtime_error("usage: employee_scheduling_optimaru <time_limit_seconds>");
        const int time_limit_seconds = std::stoi(argv[1]);
        const std::string input((std::istreambuf_iterator<char>(std::cin)),
                                std::istreambuf_iterator<char>());
        Problem problem = ParseInput(input);
        std::cout << json::serialize(Solve(problem, time_limit_seconds)) << '\n';
        return EXIT_SUCCESS;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return EXIT_FAILURE;
    }
}
