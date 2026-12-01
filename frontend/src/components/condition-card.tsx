import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { ArrowRight, TrendDown, TrendUp, type Icon } from "@phosphor-icons/react";

interface ConditionCardProps {
  title: string;
  value: string;
  unit?: string;
  icon: Icon;
  trend?: "up" | "down" | "stable";
  trendValue?: string;
}

export function ConditionCard({ 
  title, 
  value, 
  unit, 
  icon: Icon, 
  trend, 
  trendValue,
  children
}: ConditionCardProps) {
  const getTrendColor = () => {
    switch (trend) {
      case "up":
        return "text-red-500";
      case "down":
        return "text-green-500";
      case "stable":
        return "text-gray-500";
      default:
        return "text-gray-500";
    }
  };

  const getTrendIcon = () => {
    switch (trend) {
      case "up":
        return <TrendUp className="h-3 w-3" />;
      case "down":
        return <TrendDown className="h-3 w-3" />;
      case "stable":
        return <ArrowRight className="h-3 w-3" />;
      default:
        return null;
    }
  };

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="text-sm font-medium text-muted-foreground">
          {title}
        </CardTitle>
        <Icon className="h-4 w-4 text-muted-foreground" />
      </CardHeader>
      <CardContent>
        <div className="flex items-baseline space-x-1">
          <div className="text-2xl font-bold">
            {value}
          </div>
          {unit && (
            <span className="text-sm text-muted-foreground">
              {unit}
            </span>
          )}
        </div>
        {trendValue && (
          <div className={`flex items-center text-xs ${trend ? getTrendColor() : "text-muted-foreground"} mt-1`}>
            {trend && <span className="mr-1 inline-flex" aria-hidden="true">{getTrendIcon()}</span>}
            {trendValue}
          </div>
        )}
    {children && <div className="mt-4">{children}</div>}
      </CardContent>
    </Card>
  );
}