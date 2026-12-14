// Delivery routing at scale on optimaru's own vehicle-routing use case
// (optimaru.vehicle_routing), compiled from the pinned open-source sdist and
// solved on this machine.
//
// The ruleset maps one to one onto the use case's default constraints:
// vehicle capacity (hard), each service ending by its delivery's max_end with
// waiting allowed before min_start (hard: the use case's time window), every
// delivery placed (medium: unassigned visits), and travel time (soft). Both
// the duration and the distance matrix are the benchmark's integer travel
// rule, the same one the validator applies. One worker, the engine's
// default configuration (`Solver::Config()`, what
// `optimaru.vehicle_routing.solve_request` starts from).
//
// stdin:  the shared delivery-scale instance document (instance_json.py)
// argv:   <time_limit_seconds> | --version
// stdout: {"routes": [[delivery, ...], ...], "fresh_cost": int, ...}

#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

#include <boost/json.hpp>
#include <boost/json/src.hpp>

#include "vrp/model/domain.hpp"
#include "vrp/score/score_calculator.hpp"
#include "vrp/solver.hpp"

namespace json = boost::json;

namespace {

struct DeliveryInstance {
    double speed_mps = 0.0;
    std::int64_t depot_x = 0;
    std::int64_t depot_y = 0;
    std::int64_t departure_time = 0;
    int vehicle_count = 0;
    std::int64_t capacity = 0;
    std::vector<std::int64_t> xs, ys, demands, min_starts, max_ends, services;
};

std::int64_t AsInt(const json::value& value) {
    if (value.is_int64()) return value.as_int64();
    if (value.is_uint64()) return static_cast<std::int64_t>(value.as_uint64());
    if (value.is_double()) return static_cast<std::int64_t>(std::llround(value.as_double()));
    throw std::runtime_error("expected a numeric JSON value");
}

std::vector<std::int64_t> IntArray(const json::object& root, const char* key) {
    std::vector<std::int64_t> values;
    for (const json::value& value : root.at(key).as_array()) values.push_back(AsInt(value));
    return values;
}

DeliveryInstance ParseInput(const std::string& input) {
    const json::object root = json::parse(input).as_object();
    DeliveryInstance instance;
    const json::value& speed = root.at("speed_mps");
    instance.speed_mps = speed.is_double() ? speed.as_double() : static_cast<double>(AsInt(speed));
    const json::array& depot = root.at("depot").as_array();
    instance.depot_x = AsInt(depot.at(0));
    instance.depot_y = AsInt(depot.at(1));
    instance.departure_time = AsInt(root.at("departure_time"));
    instance.vehicle_count = static_cast<int>(AsInt(root.at("vehicle_count")));
    instance.capacity = AsInt(root.at("capacity"));
    instance.xs = IntArray(root, "xs");
    instance.ys = IntArray(root, "ys");
    instance.demands = IntArray(root, "demands");
    instance.min_starts = IntArray(root, "min_starts");
    instance.max_ends = IntArray(root, "max_ends");
    instance.services = IntArray(root, "services");
    const std::size_t n = instance.xs.size();
    if (instance.ys.size() != n || instance.demands.size() != n || instance.min_starts.size() != n ||
        instance.max_ends.size() != n || instance.services.size() != n) {
        throw std::runtime_error("delivery arrays must have the same length");
    }
    return instance;
}

// The benchmark's travel rule (domain.models.travel_seconds): Euclidean metres
// over the speed, rounded half up to whole seconds.
std::int64_t TravelSeconds(std::int64_t ax, std::int64_t ay, std::int64_t bx, std::int64_t by,
                           double speed_mps) {
    const std::int64_t dx = ax - bx;
    const std::int64_t dy = ay - by;
    return static_cast<std::int64_t>(
            std::floor(std::sqrt(static_cast<double>(dx * dx + dy * dy)) / speed_mps + 0.5));
}

vrp::VehicleRoutePlan BuildPlan(const DeliveryInstance& instance) {
    const std::size_t deliveries = instance.xs.size();
    const std::size_t n = deliveries + 1;  // location 0 is the depot
    std::vector<std::int64_t> xs{instance.depot_x};
    std::vector<std::int64_t> ys{instance.depot_y};
    xs.insert(xs.end(), instance.xs.begin(), instance.xs.end());
    ys.insert(ys.end(), instance.ys.begin(), instance.ys.end());

    vrp::VehicleRoutePlan plan;
    plan.name = "delivery-scale";
    for (std::size_t i = 0; i < n; ++i) {
        vrp::Location location;
        // optimaru's harness passes planar (x, y) as (latitude, longitude) =
        // (y, x); with explicit matrices they feed no default constraint.
        location.latitude = static_cast<double>(ys[i]);
        location.longitude = static_cast<double>(xs[i]);
        location.index = static_cast<int>(i);
        plan.locations.push_back(location);
    }
    vrp::Matrix travel(n, std::vector<std::int64_t>(n, 0));
    for (std::size_t i = 0; i < n; ++i) {
        for (std::size_t j = 0; j < n; ++j) {
            if (i != j) travel[i][j] = TravelSeconds(xs[i], ys[i], xs[j], ys[j], instance.speed_mps);
        }
    }
    for (int k = 0; k < instance.vehicle_count; ++k) {
        vrp::Vehicle vehicle;
        vehicle.id = "V" + std::to_string(k + 1);
        vehicle.capacity = static_cast<int>(instance.capacity);
        vehicle.startLocationIndex = 0;
        vehicle.endLocationIndex = 0;
        vehicle.profileIndex = 0;
        vehicle.departureTime = instance.departure_time;
        vehicle.maxEndTime = 0;  // the ruleset has no depot closing time
        plan.vehicles.push_back(std::move(vehicle));
    }
    for (std::size_t d = 0; d < deliveries; ++d) {
        vrp::Visit visit;
        visit.id = std::to_string(d);
        visit.name = visit.id;
        visit.locationIndex = static_cast<int>(d + 1);
        visit.demand = static_cast<int>(instance.demands[d]);
        visit.minStartTime = instance.min_starts[d];
        visit.maxEndTime = instance.max_ends[d];  // bounds arrival-or-opening + service
        visit.serviceDuration = instance.services[d];
        visit.unassignedPenaltyMinutes = 1;
        plan.visits.push_back(std::move(visit));
    }
    plan.distanceMatrices.push_back(travel);
    plan.durationMatrices.push_back(std::move(travel));
    return plan;
}

json::object Solve(const DeliveryInstance& instance, int time_limit_seconds) {
    vrp::VehicleRoutePlan plan = BuildPlan(instance);
    std::size_t routed = 0;
    for (const vrp::Vehicle& vehicle : plan.vehicles) routed += vehicle.visitIndices.size();
    json::object witness;
    witness["adapter_hint_count"] = 0;
    witness["preliminary_solve_count"] = 0;
    witness["fallback_solution_enabled"] = false;
    witness["preassigned_scalar_variables"] = 0;
    witness["prefilled_list_variables"] = routed;
    witness["parallel_solver_count"] = 1;

    vrp::Solver::Config config;
    config.time_limit = std::chrono::seconds(time_limit_seconds);
    config.parallel_solver_count = 1;
    vrp::Solver(config).solve(plan);
    const vrp::Score reported = plan.score;
    vrp::ScoreCalculator::score(plan);

    const vrp::Matrix& travel = plan.durationMatrices.front();
    json::array routes;
    std::int64_t fresh_cost = 0;
    for (const vrp::Vehicle& vehicle : plan.vehicles) {
        json::array route;
        std::size_t previous = 0;
        for (const int visit_index : vehicle.visitIndices) {
            const std::size_t location = static_cast<std::size_t>(visit_index) + 1;
            fresh_cost += travel[previous][location];
            route.emplace_back(visit_index);
            previous = location;
        }
        if (!vehicle.visitIndices.empty()) fresh_cost += travel[previous][0];
        routes.emplace_back(std::move(route));
    }

    json::object output;
    output["routes"] = std::move(routes);
    output["reported_cost"] = static_cast<std::int64_t>(std::llround(-reported.soft));
    output["fresh_cost"] = fresh_cost;
    output["reported_score"] = reported.str();
    output["fresh_score"] = plan.score.str();
    output["feasible"] = plan.score.feasible();
    output["unassigned"] = static_cast<std::int64_t>(plan.unassignedVisitIndices.size());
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
        if (argc != 2) throw std::runtime_error("usage: delivery_scale_optimaru <time_limit_seconds>");
        const int time_limit_seconds = std::stoi(argv[1]);
        const std::string input((std::istreambuf_iterator<char>(std::cin)),
                                std::istreambuf_iterator<char>());
        const DeliveryInstance instance = ParseInput(input);
        std::cout << json::serialize(Solve(instance, time_limit_seconds)) << '\n';
        return EXIT_SUCCESS;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return EXIT_FAILURE;
    }
}
