// Hospital rostering at scale on optimaru's own employee-scheduling use case
// (optimaru.employee_scheduling), compiled from the pinned open-source sdist
// and solved on this machine.
//
// The roster is solved by the use case's solver (its skill-aware
// construction, guided change/swap moves, employee window and repair moves,
// ruin & recreate) through its plugin-calculator path, the one
// `optimaru.employee_scheduling.solve` takes: a constraint assembly scored by
// the engine's decomposed objective. The assembly states the benchmark
// ruleset exactly (validation.py), in the engine's units:
//
//   hard  unassigned shift                       1 per shift   (use case's UnassignedShiftsCost)
//   hard  required skill                        10 per shift
//   hard  overlapping shifts                    20 per minute (use case's ShiftOverlapCost)
//   hard  rest below 600 minutes                20 per minute (use case's MinRestCost)
//   hard  two shifts touching one calendar day  20 per pair
//   hard  minutes on an unavailable day         20 per minute
//   soft  undesired days touched                10 per (shift, day)
//   soft  desired days touched                 -10 per (shift, day)  (a reward)
//   soft  balance                               (shift count)^2 per employee
//
// The use case's own skill, unavailability and preference costs keep a full
// (employee x shift) table each, 10^9 cells at this instance's size, and
// their day rule counts shifts by start day only; the ruleset's versions are
// written here on the same UnitConstraint contract, computed per member from
// each employee's sorted day lists. One search, the solver's default
// configuration (`Solver::Config()`, what the Python solve starts from).
//
// stdin:  the shared hospital-scale instance document (instance_json.py)
// argv:   <time_limit_seconds> | --version
// stdout: {"assignments": [employee | null, ...], "fresh_cost": int, ...}

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <iterator>
#include <memory>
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

constexpr std::int64_t kMinutesPerDay = 1440;
constexpr std::int64_t kMinimumRestMinutes = 600;
constexpr double kRequiredSkillHard = 10.0;
constexpr double kStructuralMinuteHard = 20.0;
constexpr double kOneShiftPerDayHard = 20.0;
constexpr double kPreferenceSoft = 10.0;

struct HospitalData {
    std::vector<std::int64_t> start, end, first_day, last_day;
    std::vector<int> required_skill;
    std::vector<std::uint64_t> employee_skills;           // bit k = skill k
    std::vector<std::vector<std::int64_t>> unavailable;  // sorted days per employee
    std::vector<std::vector<std::int64_t>> desired;
    std::vector<std::vector<std::int64_t>> undesired;

    static bool Contains(const std::vector<std::int64_t>& days, std::int64_t day) {
        return std::binary_search(days.begin(), days.end(), day);
    }
    // Minutes of shift `s` inside calendar day `day`.
    std::int64_t MinutesOn(int s, std::int64_t day) const {
        const std::int64_t day_start = day * kMinutesPerDay;
        const std::int64_t day_end = day_start + kMinutesPerDay;
        return std::max<std::int64_t>(0, std::min(end[s], day_end) - std::max(start[s], day_start));
    }
    std::int64_t UnavailableMinutes(int e, int s) const {
        std::int64_t minutes = 0;
        for (std::int64_t day = first_day[s]; day <= last_day[s]; ++day)
            if (Contains(unavailable[e], day)) minutes += MinutesOn(s, day);
        return minutes;
    }
    std::int64_t Touched(const std::vector<std::int64_t>& days, int s) const {
        std::int64_t count = 0;
        for (std::int64_t day = first_day[s]; day <= last_day[s]; ++day)
            if (Contains(days, day)) ++count;
        return count;
    }
    bool LacksSkill(int e, int s) const {
        return (employee_skills[e] & (std::uint64_t{1} << required_skill[s])) == 0;
    }
    bool ShareADay(int a, int b) const {
        return first_day[a] <= last_day[b] && first_day[b] <= last_day[a];
    }
};

using Data = std::shared_ptr<const HospitalData>;

// A cost that is a sum of one term per (employee, member shift).
struct PerMemberCost : es::EsUnitConstraint {
    PerMemberCost(std::string name, double weight, optimaru::Level level, Data data)
        : UnitConstraint(std::move(name), weight, level), data_(std::move(data)) {}
    virtual double Term(int employee, int shift) const = 0;
    double cost(const es::EmployeeSchedule&, int unit,
                const std::vector<int>& members) const override {
        double total = 0;
        for (int shift : members) total += Term(unit, shift);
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
        : PerMemberCost("hospitalRequiredSkill", kRequiredSkillHard, optimaru::Level::Hard,
                        std::move(data)) {}
    double Term(int e, int s) const override { return data_->LacksSkill(e, s) ? 1.0 : 0.0; }
};

struct UnavailableMinutes final : PerMemberCost {
    explicit UnavailableMinutes(Data data)
        : PerMemberCost("hospitalUnavailableEmployee", kStructuralMinuteHard,
                        optimaru::Level::Hard, std::move(data)) {}
    double Term(int e, int s) const override {
        return static_cast<double>(data_->UnavailableMinutes(e, s));
    }
};

struct UndesiredDays final : PerMemberCost {
    explicit UndesiredDays(Data data)
        : PerMemberCost("hospitalUndesiredDay", kPreferenceSoft, optimaru::Level::Soft,
                        std::move(data)) {}
    double Term(int e, int s) const override {
        return static_cast<double>(data_->Touched(data_->undesired[e], s));
    }
};

struct DesiredDays final : PerMemberCost {
    explicit DesiredDays(Data data)
        : PerMemberCost("hospitalDesiredDay", kPreferenceSoft, optimaru::Level::Soft,
                        std::move(data)) {
        reward = true;
        level_flippable = false;
    }
    double Term(int e, int s) const override {
        return -static_cast<double>(data_->Touched(data_->desired[e], s));
    }
};

// Pairs of one employee's shifts that touch a common calendar day.
struct OneShiftPerTouchedDay final : es::EsUnitConstraint {
    explicit OneShiftPerTouchedDay(Data data)
        : UnitConstraint("hospitalOneShiftPerDay", kOneShiftPerDayHard, optimaru::Level::Hard),
          data_(std::move(data)) {}
    double cost(const es::EmployeeSchedule&, int,
                const std::vector<int>& members) const override {
        double pairs = 0;
        for (std::size_t a = 0; a < members.size(); ++a)
            for (std::size_t b = a + 1; b < members.size(); ++b)
                if (data_->ShareADay(members[a], members[b])) pairs += 1;
        return pairs;
    }
    bool supports_delta() const override { return true; }
    double delta_cost(const es::EmployeeSchedule&, int, const std::vector<int>& members,
                      int entity) const override {
        double pairs = 0;
        for (int other : members)
            if (other != entity && data_->ShareADay(entity, other)) pairs += 1;
        return pairs;
    }

private:
    Data data_;
};

// balance_assignments: the employee's shift count, squared.
struct SquaredShiftCount final : es::EsUnitConstraint {
    SquaredShiftCount()
        : UnitConstraint("hospitalBalanceAssignments", 1.0, optimaru::Level::Soft) {}
    double cost(const es::EmployeeSchedule&, int,
                const std::vector<int>& members) const override {
        const double n = static_cast<double>(members.size());
        return n * n;
    }
    bool supports_delta() const override { return true; }
    double delta_cost(const es::EmployeeSchedule&, int, const std::vector<int>& members,
                      int entity) const override {
        const bool present = std::find(members.begin(), members.end(), entity) != members.end();
        const double others = static_cast<double>(members.size()) - (present ? 1.0 : 0.0);
        return 2.0 * others + 1.0;
    }
};

std::int64_t AsInt(const json::value& value) {
    if (value.is_int64()) return value.as_int64();
    if (value.is_uint64()) return static_cast<std::int64_t>(value.as_uint64());
    if (value.is_double()) return static_cast<std::int64_t>(std::llround(value.as_double()));
    throw std::runtime_error("expected a numeric JSON value");
}

std::vector<std::int64_t> SortedDays(const json::value& value) {
    std::vector<std::int64_t> days;
    for (const json::value& day : value.as_array()) days.push_back(AsInt(day));
    std::sort(days.begin(), days.end());
    days.erase(std::unique(days.begin(), days.end()), days.end());
    return days;
}

struct Problem {
    std::shared_ptr<HospitalData> data;
    es::EmployeeSchedule schedule;
};

Problem ParseInput(const std::string& input) {
    const json::object root = json::parse(input).as_object();
    Problem problem;
    problem.data = std::make_shared<HospitalData>();
    HospitalData& data = *problem.data;
    for (const json::value& employee_value : root.at("employees").as_array()) {
        const json::object& employee = employee_value.as_object();
        es::Employee row;
        row.name = "E" + std::to_string(problem.schedule.employees.size());
        std::uint64_t mask = 0;
        for (const json::value& skill : employee.at("skills").as_array()) {
            const std::int64_t k = AsInt(skill);
            if (k < 0 || k >= 64) throw std::runtime_error("skill index outside 0..63");
            mask |= std::uint64_t{1} << k;
            row.skills.insert("S" + std::to_string(k));
        }
        data.employee_skills.push_back(mask);
        data.unavailable.push_back(SortedDays(employee.at("unavailable_days")));
        data.desired.push_back(SortedDays(employee.at("desired_days")));
        data.undesired.push_back(SortedDays(employee.at("undesired_days")));
        row.unavailableDates.insert(data.unavailable.back().begin(), data.unavailable.back().end());
        row.desiredDates.insert(data.desired.back().begin(), data.desired.back().end());
        row.undesiredDates.insert(data.undesired.back().begin(), data.undesired.back().end());
        problem.schedule.employees.push_back(std::move(row));
    }
    for (const json::value& shift_value : root.at("shifts").as_array()) {
        const json::object& shift = shift_value.as_object();
        es::Shift row;
        row.id = "T" + std::to_string(problem.schedule.shifts.size());
        row.start = AsInt(shift.at("start"));
        row.end = AsInt(shift.at("end"));
        if (row.end <= row.start) throw std::runtime_error("a shift must end after it starts");
        row.location = "H" + std::to_string(AsInt(shift.at("hub")));
        const std::int64_t skill = AsInt(shift.at("required_skill"));
        if (skill < 0 || skill >= 64) throw std::runtime_error("skill index outside 0..63");
        row.requiredSkill = "S" + std::to_string(skill);
        row.employeeIndex = -1;
        data.start.push_back(row.start);
        data.end.push_back(row.end);
        data.first_day.push_back(row.start / kMinutesPerDay);
        data.last_day.push_back((row.end - 1) / kMinutesPerDay);
        data.required_skill.push_back(static_cast<int>(skill));
        problem.schedule.shifts.push_back(std::move(row));
    }
    return problem;
}

struct Evaluation {
    std::int64_t hard_violations = 0;
    std::int64_t soft_cost = 0;
};

// The validator's rules on the returned roster (validation.py), counted.
Evaluation Evaluate(const HospitalData& data, const es::EmployeeSchedule& schedule) {
    Evaluation evaluation;
    std::vector<std::vector<int>> by_employee(schedule.employees.size());
    for (std::size_t s = 0; s < schedule.shifts.size(); ++s) {
        const int e = schedule.shifts[s].employeeIndex;
        if (e < 0) {
            ++evaluation.hard_violations;
            continue;
        }
        by_employee[static_cast<std::size_t>(e)].push_back(static_cast<int>(s));
    }
    for (std::size_t e = 0; e < by_employee.size(); ++e) {
        std::vector<int>& shifts = by_employee[e];
        std::sort(shifts.begin(), shifts.end(), [&](int a, int b) {
            return data.start[a] != data.start[b] ? data.start[a] < data.start[b] : a < b;
        });
        const int employee = static_cast<int>(e);
        for (std::size_t i = 0; i < shifts.size(); ++i) {
            const int s = shifts[i];
            if (data.LacksSkill(employee, s)) ++evaluation.hard_violations;
            if (data.UnavailableMinutes(employee, s) > 0) ++evaluation.hard_violations;
            evaluation.soft_cost += 10 * (data.Touched(data.undesired[e], s) -
                                          data.Touched(data.desired[e], s));
            for (std::size_t j = i + 1; j < shifts.size(); ++j) {
                const int t = shifts[j];
                if (data.ShareADay(s, t)) ++evaluation.hard_violations;
                if (data.start[t] < data.end[s]) {
                    ++evaluation.hard_violations;
                } else if (data.start[t] - data.end[s] < kMinimumRestMinutes) {
                    ++evaluation.hard_violations;
                }
            }
        }
        const std::int64_t count = static_cast<std::int64_t>(shifts.size());
        evaluation.soft_cost += count * count;
    }
    return evaluation;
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
            .emplace<es::UnassignedShiftsCost>(1.0)
            .emplace<RequiredSkill>(data)
            .emplace<es::ShiftOverlapCost>(kStructuralMinuteHard)
            .emplace<es::MinRestCost>(kStructuralMinuteHard, kMinimumRestMinutes)
            .emplace<OneShiftPerTouchedDay>(data)
            .emplace<UnavailableMinutes>(data)
            .emplace<UndesiredDays>(data)
            .emplace<DesiredDays>(data)
            .emplace<SquaredShiftCount>()
            .into(calculator);

    es::Solver::Config config;
    config.time_limit = std::chrono::seconds(time_limit_seconds);
    config.parallel_solver_count = 1;
    es::Solver(config).solve(schedule, calculator);

    const Evaluation fresh = Evaluate(*data, schedule);
    json::array assignments;
    for (const es::Shift& shift : schedule.shifts) {
        if (shift.employeeIndex < 0) {
            assignments.emplace_back(nullptr);
        } else {
            assignments.emplace_back(shift.employeeIndex);
        }
    }
    const std::int64_t reported_cost = static_cast<std::int64_t>(std::llround(-schedule.score.soft));
    json::object output;
    output["assignments"] = std::move(assignments);
    output["reported_cost"] = reported_cost;
    output["fresh_cost"] = fresh.soft_cost;
    output["reported_score"] = schedule.score.str();
    output["fresh_score"] = std::to_string(-fresh.hard_violations) + "hard/" +
                            std::to_string(-fresh.soft_cost) + "soft";
    output["hard_violations"] = fresh.hard_violations;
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
        if (argc != 2) throw std::runtime_error("usage: hospital_scale_optimaru <time_limit_seconds>");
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
