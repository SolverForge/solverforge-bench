// CVRP on optimaru's own vehicle-routing use case (optimaru.vehicle_routing),
// compiled from the pinned open-source sdist and solved on this machine.
//
// The plan is built the way optimaru's published CVRPLIB harness builds it
// (benchmarks/vehicle-routing/vrp_benchmark/solvers/engine.py in the optimaru
// repository): the rounded CVRPLIB matrix as every vehicle's travel time,
// round trips from the depot, a 60-second service and deadlines that cannot
// bind, so the engine's objective is exactly the CVRPLIB distance; a fleet
// that cannot bind (30% above the capacity lower bound, plus three); one
// worker; the engine's default configuration, as `Solver::Config()` gives it
// to `optimaru.vehicle_routing.solve_request`.
//
// stdin:  {"capacity": int, "demand": [int, ...], "edge_weight": [[int, ...], ...]}
// argv:   <time_limit_seconds> | --version
// stdout: {"routes": [[node, ...], ...], "cost": int, "score": str, ...}

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <iterator>
#include <numeric>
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

constexpr std::int64_t kServiceSeconds = 60;

struct CvrpInstance {
    std::int64_t capacity = 0;
    std::vector<std::int64_t> demand;
    std::vector<std::vector<std::int64_t>> edge_weight;
    std::vector<std::pair<double, double>> coordinates;
};

std::int64_t AsInt(const json::value& value) {
    if (value.is_int64()) return value.as_int64();
    if (value.is_uint64()) return static_cast<std::int64_t>(value.as_uint64());
    if (value.is_double()) return static_cast<std::int64_t>(std::llround(value.as_double()));
    throw std::runtime_error("expected a numeric JSON value");
}

double AsDouble(const json::value& value) {
    if (value.is_double()) return value.as_double();
    return static_cast<double>(AsInt(value));
}

CvrpInstance ParseInput(const std::string& input) {
    const json::object root = json::parse(input).as_object();
    CvrpInstance instance;
    instance.capacity = AsInt(root.at("capacity"));
    for (const json::value& demand : root.at("demand").as_array()) {
        instance.demand.push_back(AsInt(demand));
    }
    for (const json::value& row_value : root.at("edge_weight").as_array()) {
        std::vector<std::int64_t> row;
        for (const json::value& distance : row_value.as_array()) row.push_back(AsInt(distance));
        instance.edge_weight.push_back(std::move(row));
    }
    for (const json::value& point : root.at("node_coord").as_array()) {
        const json::array& xy = point.as_array();
        instance.coordinates.emplace_back(AsDouble(xy.at(0)), AsDouble(xy.at(1)));
    }
    const std::size_t n = instance.demand.size();
    if (n < 2 || instance.edge_weight.size() != n || instance.coordinates.size() != n) {
        throw std::runtime_error("demand, edge_weight and node_coord must cover the same nodes");
    }
    return instance;
}

// optimaru's harness fleet (instance.free_fleet): 30% above the capacity
// lower bound, plus three, so the fleet never binds and vehicles may stay unused.
int FreeFleet(const CvrpInstance& instance) {
    const std::int64_t total = std::accumulate(instance.demand.begin() + 1, instance.demand.end(),
                                               std::int64_t{0});
    const double lower_bound = static_cast<double>(total) / static_cast<double>(instance.capacity);
    return static_cast<int>(std::ceil(lower_bound * 1.3)) + 3;
}

vrp::VehicleRoutePlan BuildPlan(const CvrpInstance& instance) {
    const std::size_t n = instance.demand.size();
    const std::int64_t longest_leg = [&] {
        std::int64_t longest = 0;
        for (const auto& row : instance.edge_weight)
            longest = std::max(longest, *std::max_element(row.begin(), row.end()));
        return longest;
    }();
    const std::int64_t customers = static_cast<std::int64_t>(n) - 1;
    // Past the longest possible route: every leg at the longest distance and
    // every service included, so no deadline can bind.
    const std::int64_t deadline = longest_leg * (customers + 1) + kServiceSeconds * customers + 1;

    vrp::VehicleRoutePlan plan;
    plan.name = "cvrp";
    for (std::size_t node = 0; node < n; ++node) {
        vrp::Location location;
        // optimaru's harness hands the instance's (x, y) to the engine as
        // (latitude, longitude) = (y, x); the matrices below are explicit, so
        // the coordinates feed only the engine's geometric neighbourhoods.
        location.latitude = instance.coordinates[node].second;
        location.longitude = instance.coordinates[node].first;
        location.index = static_cast<int>(node);
        plan.locations.push_back(location);
    }
    const int fleet = FreeFleet(instance);
    for (int k = 0; k < fleet; ++k) {
        vrp::Vehicle vehicle;
        vehicle.id = "V" + std::to_string(k + 1);
        vehicle.capacity = static_cast<int>(instance.capacity);
        vehicle.startLocationIndex = 0;
        vehicle.endLocationIndex = 0;
        vehicle.profileIndex = 0;
        vehicle.departureTime = 0;
        vehicle.maxEndTime = 0;  // no limit
        plan.vehicles.push_back(std::move(vehicle));
    }
    for (std::size_t node = 1; node < n; ++node) {
        vrp::Visit visit;
        visit.id = std::to_string(node);
        visit.name = visit.id;
        visit.locationIndex = static_cast<int>(node);
        visit.demand = static_cast<int>(instance.demand[node]);
        visit.minStartTime = 0;
        visit.maxEndTime = deadline;
        visit.serviceDuration = kServiceSeconds;
        visit.unassignedPenaltyMinutes = 1;
        plan.visits.push_back(std::move(visit));
    }
    plan.durationMatrices.push_back(instance.edge_weight);
    plan.distanceMatrices.push_back(instance.edge_weight);
    return plan;
}

json::object FairStartWitness(const vrp::VehicleRoutePlan& plan) {
    std::size_t routed = 0;
    for (const vrp::Vehicle& vehicle : plan.vehicles) routed += vehicle.visitIndices.size();
    json::object witness;
    witness["adapter_hint_count"] = 0;
    witness["preliminary_solve_count"] = 0;
    witness["fallback_solution_enabled"] = false;
    witness["preassigned_scalar_variables"] = 0;
    witness["prefilled_list_variables"] = routed;
    witness["parallel_solver_count"] = 1;
    return witness;
}

json::object Solve(const CvrpInstance& instance, int time_limit_seconds) {
    vrp::VehicleRoutePlan plan = BuildPlan(instance);
    json::object witness = FairStartWitness(plan);

    vrp::Solver::Config config;
    config.time_limit = std::chrono::seconds(time_limit_seconds);
    config.parallel_solver_count = 1;
    vrp::Solver(config).solve(plan);
    vrp::ScoreCalculator::score(plan);

    json::array routes;
    std::int64_t cost = 0;
    for (const vrp::Vehicle& vehicle : plan.vehicles) {
        if (vehicle.visitIndices.empty()) continue;
        json::array route;
        std::size_t previous = 0;
        for (const int visit_index : vehicle.visitIndices) {
            const std::size_t node = static_cast<std::size_t>(visit_index) + 1;
            cost += instance.edge_weight[previous][node];
            route.emplace_back(static_cast<std::int64_t>(node));
            previous = node;
        }
        cost += instance.edge_weight[previous][0];
        routes.emplace_back(std::move(route));
    }

    json::object output;
    output["routes"] = std::move(routes);
    output["cost"] = cost;
    output["score"] = plan.score.str();
    output["feasible"] = plan.score.feasible();
    output["unassigned"] = static_cast<std::int64_t>(plan.unassignedVisitIndices.size());
    output["fleet"] = static_cast<std::int64_t>(plan.vehicles.size());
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
        if (argc != 2) throw std::runtime_error("usage: cvrp_optimaru <time_limit_seconds>");
        const int time_limit_seconds = std::stoi(argv[1]);
        const std::string input((std::istreambuf_iterator<char>(std::cin)),
                                std::istreambuf_iterator<char>());
        const CvrpInstance instance = ParseInput(input);
        std::cout << json::serialize(Solve(instance, time_limit_seconds)) << '\n';
        return EXIT_SUCCESS;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return EXIT_FAILURE;
    }
}
